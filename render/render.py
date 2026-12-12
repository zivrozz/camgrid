"""
Renders /config.yaml + env vars into /runtime/{mediamtx.yml, nginx.conf, htpasswd}
using the Jinja2 templates in /templates. Generates a self-signed cert in
/certs/ if one is not present.

Runs once as an init container; exits 0 on success, nonzero on failure.
"""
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

NGINX_VAR_RE = re.compile(r"^[a-z][a-z0-9_]*$")
# Usernames are substituted into nginx map blocks and htpasswd lines without
# escaping. Restrict to a conservative token (htpasswd-safe, no ':', no newlines,
# no whitespace) to prevent config injection from a malformed config.yaml.
USERNAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,31}$")
# Group names never reach a rendered file (groups are resolved to camera lists
# here), but keep them to the same conservative token for readability.
GROUP_RE = USERNAME_RE
# A camera list of "*" (or containing "*") means every defined camera.
ALL_CAMERAS = "*"


def die(msg: str) -> None:
    print(f"render: ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def validate(cfg: dict) -> None:
    for key in ("network", "rtsp", "cameras", "users"):
        if key not in cfg:
            die(f"config.yaml missing top-level key: {key}")

    if "lan_ip" not in cfg["network"]:
        die("network.lan_ip is required (advertised as WebRTC ICE candidate)")

    if "url_template" not in cfg["rtsp"]:
        die("rtsp.url_template is required")

    if not cfg["cameras"]:
        die("at least one camera must be defined")

    cam_names = set()
    for cam in cfg["cameras"]:
        name = cam.get("name")
        if not name:
            die("every camera needs a name")
        if not NGINX_VAR_RE.match(name.lower()):
            die(f"camera name {name!r} must be alphanumeric (used as an nginx variable name)")
        if "channel" not in cam:
            die(f"camera {name} missing 'channel'")
        cam_names.add(name)

    groups = cfg.get("groups") or {}
    if not isinstance(groups, dict):
        die("groups must be a mapping of group name -> camera list (or \"*\")")
    for g, cams in groups.items():
        if not isinstance(g, str) or not GROUP_RE.match(g):
            die(
                f"group name {g!r} is invalid: must be 1-32 chars, start with a letter/digit/underscore, "
                "and contain only letters, digits, '_', '.', or '-'"
            )
        check_camera_list(cams, cam_names, f"group {g}")

    usernames = set()
    for user in cfg["users"]:
        u = user.get("username")
        if not u:
            die("every user needs a username")
        if not isinstance(u, str) or not USERNAME_RE.match(u):
            die(
                f"username {u!r} is invalid: must be 1-32 chars, start with a letter/digit/underscore, "
                "and contain only letters, digits, '_', '.', or '-'"
            )
        if u in usernames:
            die(f"duplicate user: {u}")
        usernames.add(u)
        if "password_hash" not in user:
            die(f"user {u} missing password_hash")
        check_camera_list(user.get("cameras"), cam_names, f"user {u}")
        user_groups = user.get("groups") or []
        if not isinstance(user_groups, list):
            die(f"user {u}: groups must be a list of group names")
        for g in user_groups:
            if g not in groups:
                die(f"user {u} references undefined group: {g}")


def check_camera_list(cams, cam_names: set, owner: str) -> None:
    """A camera list is null/[] (no cameras), "*" (all), or a list of names."""
    if cams is None or cams == ALL_CAMERAS:
        return
    if not isinstance(cams, list):
        die(f"{owner}: cameras must be a list of camera names or \"*\"")
    for cam in cams:
        if cam != ALL_CAMERAS and cam not in cam_names:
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
    cfg = yaml.safe_load(CONFIG.read_text())
    validate(cfg)
    resolve_user_cameras(cfg)
    expand_rtsp_urls(cfg)
    render_templates(cfg)
    ensure_cert(cfg)
    print("render: done")


if __name__ == "__main__":
    main()
