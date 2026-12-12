"""
Renders /config.yaml + env vars into /runtime/{mediamtx.yml, nginx.conf, htpasswd}
using the Jinja2 templates in /templates. Generates a self-signed cert in
/certs/ if one is not present.

Runs once as an init container; exits 0 on success, nonzero on failure.
"""
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

CONFIG = Path("/config.yaml")
TEMPLATES = Path("/templates")
RUNTIME = Path("/runtime")
CERTS = Path("/certs")

# Camera names become nginx variable names ($<lowercased name>_ok), regexes in
# the nginx routing map, URL path segments and MediaMTX path names — all without
# escaping, so keep them to a plain identifier.
CAMERA_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
# Compared lowercased. cam_request would collide with nginx's $cam_request_ok
# routing variable; all / all_others are MediaMTX catch-all path names, which
# would make MediaMTX serve that camera under *any* path.
RESERVED_CAMERA_NAMES = {"cam_request", "all", "all_others"}

# Usernames are substituted into nginx map blocks and htpasswd lines without
# escaping. Restrict to a conservative token (htpasswd-safe, no ':', no newlines,
# no whitespace) to prevent config injection from a malformed config.yaml.
USERNAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,31}$")
# These are keywords inside an nginx `map` block; as usernames they either stop
# nginx from starting or are silently swallowed (the user's ACL line vanishes).
RESERVED_USERNAMES = {"default", "hostnames", "include", "volatile"}
USER_KEYS = {"username", "password_hash", "cameras", "groups"}

# Group names never reach a rendered file (groups are resolved to camera lists
# here), but keep them to the same conservative token for readability.
GROUP_RE = USERNAME_RE
# A camera list of "*" (or containing "*") means every defined camera.
ALL_CAMERAS = "*"

# password_hash lands in htpasswd as `user:hash`. Printable ASCII without ':' or
# whitespace keeps it to one field on one line.
HASH_SAFE_RE = re.compile(r"^[\x21-\x39\x3b-\x7e]+$")
# What nginx:alpine can actually verify: bcrypt, apr1/md5, sha256/sha512 crypt, {SHA}/{SSHA}.
HASH_KNOWN_RE = re.compile(
    r"^(\$2[abxy]\$\d\d\$[./A-Za-z0-9]{53}|\$apr1\$.+|\$[156]\$.+|\{SS?HA\}.+)$"
)

HOSTNAME_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
# Characters that would break out of (or be interpreted inside) a double-quoted
# nginx string or the /api/me JSON: '"', backslash, nginx's `$`, control chars.
UNSAFE_TEXT_RE = re.compile(r"""["\\$\x00-\x1f\x7f]""")

IDENT_RULES = (
    "must be 1-32 chars, start with a letter/digit/underscore, "
    "and contain only letters, digits, '_', '.', or '-'"
)


def die(msg: str) -> None:
    print(f"render: ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def warn(msg: str) -> None:
    print(f"render: WARNING: {msg}", file=sys.stderr)


class UniqueKeyLoader(yaml.SafeLoader):
    """
    SafeLoader that rejects duplicate mapping keys. Plain PyYAML silently keeps
    the last one, so a group (or a user's `cameras:`) defined twice would have
    one definition quietly discarded — not acceptable in a permissions file.
    """

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=True)
            try:
                duplicate = key in seen
                seen.add(key)
            except TypeError:
                continue  # unhashable key; the base class reports it properly
            if duplicate:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark
                )
        return super().construct_mapping(node, deep)


def load_config() -> dict:
    try:
        cfg = yaml.load(CONFIG.read_text(), Loader=UniqueKeyLoader)
    except yaml.YAMLError as e:
        die(f"config.yaml is not valid YAML: {e}")
    if not isinstance(cfg, dict):
        die("config.yaml must be a mapping with network / rtsp / cameras / users keys")
    return cfg


def check_text(value, what: str) -> None:
    """Free-text values that get embedded in a quoted nginx or YAML string."""
    if not isinstance(value, str) or UNSAFE_TEXT_RE.search(value):
        die(f"{what} must be plain text without double quotes, backslashes, '$' or control characters")


def validate(cfg: dict) -> None:
    for key, kind in (("network", dict), ("rtsp", dict), ("cameras", list), ("users", list)):
        if key not in cfg:
            die(f"config.yaml missing top-level key: {key}")
        if not isinstance(cfg[key], kind):
            die(f"config.yaml: {key} must be a {'mapping' if kind is dict else 'list'}")

    validate_network(cfg["network"])

    if not isinstance(cfg["rtsp"].get("url_template"), str):
        die("rtsp.url_template is required")

    cam_names = validate_cameras(cfg["cameras"])
    groups = validate_groups(cfg, cam_names)
    validate_users(cfg["users"], cam_names, groups)


def validate_network(net: dict) -> None:
    if "lan_ip" not in net:
        die("network.lan_ip is required (advertised as WebRTC ICE candidate)")
    try:
        ipaddress.ip_address(str(net["lan_ip"]))
    except ValueError:
        die(f"network.lan_ip {net['lan_ip']!r} is not a valid IP address")
    hostname = net.get("hostname")
    if hostname is not None and not (isinstance(hostname, str) and HOSTNAME_RE.fullmatch(hostname)):
        die(f"network.hostname {hostname!r} is not a valid DNS name")
    for key in ("realm", "title", "webrtc_allow_origin"):
        if net.get(key) is not None:
            check_text(net[key], f"network.{key}")


def validate_cameras(cameras: list) -> set:
    if not cameras:
        die("at least one camera must be defined")

    by_lower = {}
    for cam in cameras:
        if not isinstance(cam, dict):
            die(f"camera entry {cam!r} must be a mapping with name and channel")
        name = cam.get("name")
        if name is None or name == "":
            die("every camera needs a name")
        if not isinstance(name, str):
            die(f"camera name {name!r} must be a string — quote it in config.yaml")
        if not CAMERA_RE.fullmatch(name):
            die(
                f"camera name {name!r} is invalid: must start with a letter and contain only "
                "letters, digits and '_' (used as an nginx variable name and URL path)"
            )
        key = name.lower()
        if key in RESERVED_CAMERA_NAMES:
            die(f"camera name {name!r} is reserved (used internally by nginx/MediaMTX) — pick another")
        # nginx variables are case-insensitive: Front and front would share one
        # $front_ok ACL variable, and whoever may view one could view the other.
        if key in by_lower:
            die(
                f"camera names {by_lower[key]!r} and {name!r} collide: names must be unique "
                "ignoring letter case (they share one nginx ACL variable)"
            )
        by_lower[key] = name
        if cam.get("channel") is None:
            die(f"camera {name} missing 'channel'")
    return set(by_lower.values())


def validate_groups(cfg: dict, cam_names: set) -> dict:
    groups = cfg.get("groups")
    if groups is None:
        groups = {}
    if not isinstance(groups, dict):
        die('groups must be a mapping of group name -> camera list (or "*")')
    for g, cams in groups.items():
        if not isinstance(g, str) or not GROUP_RE.fullmatch(g):
            die(f"group name {g!r} is invalid: {IDENT_RULES}")
        check_camera_list(cams, cam_names, f"group {g}")
    return groups


def validate_users(users: list, cam_names: set, groups: dict) -> None:
    by_lower = {}
    used_groups = set()
    for user in users:
        if not isinstance(user, dict):
            die(f"user entry {user!r} must be a mapping with username and password_hash")
        u = user.get("username")
        if u is None or u == "":
            die("every user needs a username")
        if not isinstance(u, str) or not USERNAME_RE.fullmatch(u):
            die(f"username {u!r} is invalid: {IDENT_RULES}")
        key = u.lower()
        if key in RESERVED_USERNAMES:
            die(f"username {u!r} is reserved (an nginx map keyword) — pick another")
        # nginx `map` matches usernames case-insensitively, so Bob and bob would
        # be one ACL entry (nginx refuses to start on the conflict).
        if key in by_lower:
            die(
                f"duplicate user: {u}" if by_lower[key] == u else
                f"usernames {by_lower[key]!r} and {u!r} collide: usernames must be unique ignoring letter case"
            )
        by_lower[key] = u

        unknown = sorted(str(k) for k in user.keys() - USER_KEYS)
        if unknown:
            warn(
                f"user {u}: ignoring unknown key(s) {', '.join(unknown)} "
                f"(known: {', '.join(sorted(USER_KEYS))}) — typo?"
            )

        check_password_hash(u, user.get("password_hash"))
        check_camera_list(user.get("cameras"), cam_names, f"user {u}")

        user_groups = user.get("groups")
        if user_groups is None:
            user_groups = []
        if not isinstance(user_groups, list):
            die(f"user {u}: groups must be a list of group names, e.g. groups: [family]")
        for g in user_groups:
            if not isinstance(g, str) or g not in groups:
                die(f"user {u} references undefined group: {g}")
            used_groups.add(g)

    for g in sorted(groups.keys() - used_groups):
        warn(f"group {g} is defined but no user is in it")


def check_password_hash(u: str, h) -> None:
    if h is None:
        die(f"user {u} missing password_hash")
    if not isinstance(h, str) or not HASH_SAFE_RE.fullmatch(h):
        die(
            f"user {u}: password_hash must be a single hash string with no spaces or ':' "
            f"(run `htpasswd -nB {u}` and copy only the part after the colon)"
        )
    if h.startswith("{PLAIN}"):
        warn(f"user {u}: password_hash is a {{PLAIN}} plaintext password — use `htpasswd -nB {u}` instead")
    elif not HASH_KNOWN_RE.fullmatch(h):
        warn(
            f"user {u}: password_hash is not a recognized hash (placeholder or plaintext?) — "
            f"this user will not be able to log in. Generate one with `htpasswd -nB {u}`"
        )


def check_camera_list(cams, cam_names: set, owner: str) -> None:
    """A camera list is null/[] (no cameras), "*" (all), or a list of names."""
    if cams is None or cams == ALL_CAMERAS:
        return
    if not isinstance(cams, list):
        die(f'{owner}: cameras must be a list of camera names or "*"')
    for cam in cams:
        if cam == ALL_CAMERAS:
            continue
        if not isinstance(cam, str) or cam not in cam_names:
            die(f"{owner} references undefined camera: {cam}")


def expand_camera_list(cams, all_names: list) -> list:
    if cams is None:
        return []
    if cams == ALL_CAMERAS or ALL_CAMERAS in cams:
        return list(all_names)
    return list(cams)


def resolve_user_cameras(cfg: dict) -> None:
    """
    Replace each user's `cameras` with their effective list: direct cameras
    first (in the order given), then each group's cameras in the order the
    groups are listed. Duplicates are dropped, first occurrence wins. The
    templates only ever see the resolved `user.cameras`, so the nginx ACL maps
    and /api/me need no knowledge of groups.
    """
    all_names = [cam["name"] for cam in cfg["cameras"]]
    groups = cfg.get("groups") or {}
    for user in cfg["users"]:
        effective = []
        sources = [user.get("cameras")] + [groups[g] for g in (user.get("groups") or [])]
        for cams in sources:
            for cam in expand_camera_list(cams, all_names):
                if cam not in effective:
                    effective.append(cam)
        user["cameras"] = effective
        print(f"render: user {user['username']} -> {', '.join(effective) or '(no cameras)'}")


def expand_rtsp_urls(cfg: dict) -> None:
    user = os.environ.get("RTSP_USER", "")
    pw = os.environ.get("RTSP_PASS", "")
    template = cfg["rtsp"]["url_template"]
    for var, value in (("RTSP_USER", user), ("RTSP_PASS", pw)):
        if "${%s}" % var in template and not value:
            warn(f"rtsp.url_template uses ${{{var}}} but {var} is empty — check .env")
    for cam in cfg["cameras"]:
        cam["source"] = (
            template
            .replace("${RTSP_USER}", user)
            .replace("${RTSP_PASS}", pw)
            .replace("{channel}", str(cam["channel"]))
        )


def render_templates(cfg: dict) -> None:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    # JSON string syntax is valid YAML double-quoted scalar syntax. Used for
    # values we don't control the alphabet of (RTSP URLs carry the camera
    # password), so a quote in one can't end the string and inject YAML.
    env.filters["yamlstr"] = lambda v: json.dumps(str(v), ensure_ascii=False)

    RUNTIME.mkdir(parents=True, exist_ok=True)

    for tmpl, out in [
        ("mediamtx.yml.j2", "mediamtx.yml"),
        ("nginx.conf.j2", "nginx.conf"),
        ("htpasswd.j2", "htpasswd"),
    ]:
        text = env.get_template(tmpl).render(**cfg)
        (RUNTIME / out).write_text(text)
        print(f"render: wrote /runtime/{out}")


def ensure_cert(cfg: dict) -> None:
    cert = CERTS / "cert.pem"
    key = CERTS / "key.pem"
    if cert.exists() and key.exists():
        print("render: certs present, leaving them alone")
        return

    if not shutil.which("openssl"):
        die("openssl not found in image and no cert provided")

    CERTS.mkdir(parents=True, exist_ok=True)
    host = cfg["network"]["lan_ip"]
    san_parts = [f"IP:{host}", "IP:127.0.0.1", "DNS:localhost"]
    if cfg["network"].get("hostname"):
        san_parts.append(f"DNS:{cfg['network']['hostname']}")
    san = ",".join(san_parts)

    print(f"render: generating self-signed cert for {san}")
    subprocess.run(
        [
            "openssl", "req", "-x509", "-nodes",
            "-newkey", "rsa:2048",
            "-keyout", str(key),
            "-out", str(cert),
            "-days", "825",
            "-subj", f"/CN={host}",
            "-addext", f"subjectAltName={san}",
        ],
        check=True,
    )


def main() -> None:
    if not CONFIG.exists():
        die(f"{CONFIG} not found — mount it from your config.yaml")
    cfg = load_config()
    validate(cfg)
    resolve_user_cameras(cfg)
    expand_rtsp_urls(cfg)
    render_templates(cfg)
    ensure_cert(cfg)
    print("render: done")


if __name__ == "__main__":
    main()
