# CamGrid — Self-Hosted Browser Viewer for RTSP / IP Cameras

A free, self-hosted dashboard that turns any RTSP or IP camera (Dahua, Hikvision, Reolink, Amcrest, Foscam, Axis, Ubiquiti, generic ONVIF, NVR sub-streams, anything that speaks RTSP) into a low-latency live grid you can open in a normal web browser. No mobile app, no cloud account, no monthly fee, no data leaves your network.

Streams are converted from RTSP to **WebRTC** in real time by [MediaMTX](https://github.com/bluenviron/mediamtx), so latency is typically **200–800 milliseconds end-to-end on a LAN** — much faster than HLS, MJPEG, or browser-based RTSP players. Everything is driven by a single `config.yaml`. Adding a camera or a user is one edit and one command. The whole stack runs in Docker on any Linux host: a Raspberry Pi, an old desktop, a Proxmox LXC, a NAS, a cheap VPS — all fine.

> **What this is, in one sentence:** a private, browser-based, multi-camera live viewer for the IP cameras you already own.

![CamGrid — 2x2 live IP camera grid in a browser, showing four RTSP cameras streaming in real time with per-tile Picture-in-Picture and snapshot controls](docs/screenshots/grid.png)

---

## Table of contents

- [Who is this for?](#who-is-this-for)
- [Features](#features)
- [What you'll need](#what-youll-need)
- [Camera compatibility](#camera-compatibility)
- [Quick start (5 minutes)](#quick-start-5-minutes)
- [How it works](#how-it-works)
- [Configuration guide](#configuration-guide)
- [Adding cameras and users](#adding-cameras-and-users)
- [HTTPS and certificates](#https-and-certificates)
- [Daily operations](#daily-operations)
- [Performance and limits](#performance-and-limits)
- [Security model](#security-model)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Comparison with other tools](#comparison-with-other-tools)
- [Architecture and design notes](#architecture-and-design-notes)
- [Contributing](#contributing)
- [License](#license)

---

## Who is this for?

| If you are… | This will help you… |
| --- | --- |
| A homeowner with 2–8 IP cameras and an NVR you don't love | View every camera at once in a browser tab, on any device on your network, without installing the vendor's app. |
| A small business or office | Give different employees access to different cameras, with a username and password each, using a single secure web page. |
| A maker / hobbyist | Build a wall display, a hallway tablet kiosk, or an "everything I own" dashboard. |
| A developer learning WebRTC | See a working, minimal WHEP client + MediaMTX setup you can pick apart. |
| Anyone tired of slow, cloud-locked, ad-laden camera apps | Run a fast, private, ad-free viewer you fully control. |

You do **not** need to be a Linux expert. If you can install Docker and edit a text file, you can run this.

---

## Features

**Viewing**
- **Auto-laid-out grid that fills the screen**, sized to each user's camera count: 1 camera → fullscreen, 2 → side-by-side, 3 → row of three, 4 → 2×2, 5–6 → 3×2, 7–9 → 3×3, and so on (`cols = ceil(√N)`). A user who can only see two cameras gets two full-height tiles, not a 2×2 with empty cells.
- Click any tile to **maximize** it; click again or press Esc to restore.
- Per-tile **Picture-in-Picture** button — pop one camera into a floating window that stays on top while you do other work.
- **"PiP All" button** — move the entire camera grid into a Document Picture-in-Picture window (so you can watch all cameras while another app is fullscreen).
- **Snapshot button** on each tile — saves a PNG of the current frame to your downloads.
- **Auto-reconnect** when a camera momentarily drops or the network blips.
- **Mobile-friendly** — switches to a single-column portrait layout on phones automatically.
- **Sub-second latency** on a LAN. Typical glass-to-glass: 200–800 ms.

**Configuration**
- One **`config.yaml` file** is the source of truth for cameras, users, network settings, and TLS hostnames.
- A small **init container regenerates MediaMTX, nginx, and htpasswd configs from `config.yaml`** on every startup. You never edit nginx by hand.
- **Per-user, per-camera access control** — give Alice cameras 1 and 2, Bob cameras 3 and 4, admin all of them. Define **groups** (e.g. `family`, `staff`, `admins: "*"`) and assign users to them instead of repeating camera lists.
- **HTTPS by default** — auto-generated self-signed certificate, with first-class support for [`mkcert`](https://github.com/FiloSottile/mkcert) so trusted-CA certs are one command away.

**Stack**
- **MediaMTX** for RTSP → WebRTC repackaging. H.264 pass-through (no transcoding, no CPU load).
- **nginx** for HTTPS termination, Basic Auth, per-camera ACLs, and WHEP reverse proxy.
- **Docker Compose** for one-command deploy. Host networking so WebRTC ICE just works on a LAN.
- **No database**, no Redis, no message queue, no cloud dependency. Three containers, one YAML file.

**What this is *not***
- This is **not a recorder / NVR**. It does not save video to disk. (MediaMTX supports recording — adding it is straightforward but out of scope for this project.)
- This is not a motion-detection / AI-alerts system. For that, look at [Frigate](https://frigate.video/).
- This is not designed for remote viewing over the open internet. It can be tunneled through a VPN or reverse proxy, but the defaults assume LAN use.

---

## What you'll need

- **A computer running Linux on your home or office network** that stays on most of the time. Almost anything works: a Raspberry Pi 4 / 5, an old laptop with the lid closed, a Mini-PC, a Synology / TrueNAS / Unraid box, a Proxmox VM or LXC. About **2 GB of RAM** and a wired Ethernet connection is plenty.
- **Docker** and **Docker Compose** installed on that computer. ([Install instructions](https://docs.docker.com/engine/install/).)
- **RTSP-capable cameras** on the same network. Almost every IP camera made in the last decade supports RTSP — see [Camera compatibility](#camera-compatibility) below.
- **About 5 minutes** to copy a file, edit a few lines, and run one command.

That's it. No subscription, no account, no internet connectivity required after the initial Docker install.

---

## Camera compatibility

This works with any camera or NVR that exposes an **RTSP stream** — which is basically all of them. Below are the URL shapes for popular brands. Drop the right one into `config.yaml` under `rtsp.url_template` and you're done.

| Brand / family | Typical RTSP URL (sub-stream) |
| --- | --- |
| **Dahua** (and rebrands: Amcrest, Lorex, Honeywell some) | `rtsp://USER:PASS@HOST:554/cam/realmonitor?channel={channel}&subtype=1` |
| **Hikvision** (and rebrands: Annke, LaView, some Swann) | `rtsp://USER:PASS@HOST:554/Streaming/Channels/{channel}02` |
| **Reolink** | `rtsp://USER:PASS@HOST:554/h264Preview_{channel}_sub` |
| **Axis** | `rtsp://USER:PASS@HOST/axis-media/media.amp?videocodec=h264` |
| **Ubiquiti / UniFi Protect** | `rtsps://HOST:7441/<unique-token>` (one per camera; copy from UniFi UI) |
| **Foscam / older generic** | `rtsp://USER:PASS@HOST:554/videoSub` |
| **TP-Link Tapo / VIGI** | `rtsp://USER:PASS@HOST:554/stream2` |
| **ONVIF generic** | Discoverable via [ONVIF Device Manager](https://sourceforge.net/projects/onvifdm/) — usually `/onvif1` or `/Streaming/Channels/...` |

**Important caveats:**

- **Use sub-streams for grid view.** Most NVRs and many cameras have a "main" stream (1080p / 4K, high bitrate) and a "sub" stream (lower resolution, lower bitrate). The sub-stream is what you want for a multi-camera grid — viewers are seeing tiles at maybe 320×180 pixels anyway. Sub-streams are also typically H.264 even when the main stream is H.265.
- **H.264 only, pass-through.** WebRTC in browsers does not support H.265 yet. If your camera only emits H.265, the stream will not play. Workaround: configure the camera to use H.264, or add an ffmpeg transcoder to MediaMTX (not included here).
- **`{channel}` is a placeholder** that's substituted per camera. If your cameras have separate IPs (one camera per device, not an NVR), use a single template and put the full URL per-camera by varying which part `{channel}` lands in — or just write the URL per camera directly without the template.

---

## Quick start (5 minutes)

**1. Clone this repo on the machine that will run the viewer:**

```bash
git clone https://github.com/<your-fork>/camgrid.git
cd camgrid
```

**2. Copy the example files:**

```bash
cp config.example.yaml      config.yaml
cp .env.example             .env
cp docker-compose.yml.example docker-compose.yml
```

(`docker-compose.yml` is gitignored so any per-deploy tweaks you make — pinning the MediaMTX image version, adding a sidecar, mapping extra ports — stay local and don't conflict with `git pull`.)

**3. Generate a password hash** for your first user. On any Linux/macOS machine (or Git Bash on Windows):

```bash
htpasswd -nB admin
# Type a password twice. It prints:  admin:$2y$10$abc...
# Copy only the part after the colon — that's your password_hash.
```

**4. Edit `config.yaml`** in your favorite text editor:

```yaml
network:
  lan_ip: 192.168.1.10          # the IP address of THIS machine on your LAN

rtsp:
  url_template: "rtsp://${RTSP_USER}:${RTSP_PASS}@192.168.1.20:554/cam/realmonitor?channel={channel}&subtype=1"
  # ^ replace 192.168.1.20 with your NVR or camera IP; pick the right shape from
  #   the "Camera compatibility" table above.

cameras:
  - { name: Front,    channel: 1 }
  - { name: Backyard, channel: 2 }
  - { name: Garage,   channel: 3 }
  - { name: Porch,    channel: 4 }

users:
  - username: admin
    password_hash: "$2y$10$paste_your_hash_here"
    cameras: [Front, Backyard, Garage, Porch]
```

**5. Edit `.env`** with your camera's username and password:

```
RTSP_USER=admin
RTSP_PASS=your-camera-password
```

**6. Start it:**

```bash
docker compose up -d
```

The first run takes about a minute (Docker pulls images, builds the render container, generates a self-signed certificate).

**7. Open it in a browser:**

```
https://<the-ip-from-step-4>/
```

Your browser will warn that the certificate is not trusted — click through it once per device (or set up [`mkcert`](#https-and-certificates) below for a permanent fix). Enter the username and password you set, and you should see your cameras within a few seconds.

---

## How it works

```
   ┌─────────────────┐         ┌──────────────────────────────────────┐
   │  Your browser   │         │           Docker host (LAN)          │
   │  (HTTPS, WHEP)  │         │                                      │
   │                 │  HTTPS  │   ┌────────┐    ┌────────────────┐   │
   │    CamGrid      ├────────►│   │ nginx  │◄──►│    MediaMTX    │   │     ┌──────────┐
   │     page        │         │   │ + auth │    │   (RTSP→WebRTC)├───┼────►│  Camera  │
   │                 │◄────────┤   │        │    │                │   │ RTSP│  or NVR  │
   └─────────────────┘  WebRTC │   └────────┘    └────────────────┘   │     └──────────┘
                       media   │                                      │
                       (UDP)   └──────────────────────────────────────┘
```

Three Docker containers, started in order by `docker compose up -d`:

1. **`config-render`** — a tiny Python init container. Reads `config.yaml` and `.env`, validates them, then writes generated MediaMTX, nginx, and htpasswd configs into `runtime/`. If no TLS certificate is present in `certs/`, it generates a self-signed one. Runs once and exits.
2. **`mediamtx`** — the streaming engine. Pulls each camera's RTSP feed **on demand** (only while someone is watching), repackages H.264 video frames into WebRTC packets, and exposes WHEP signaling on localhost (port 8889) and WebRTC media on UDP port 8189.
3. **`web`** (nginx) — the user-facing web server. Serves the viewer page on port 443, enforces HTTPS, prompts for a Basic Auth username/password, checks which cameras the logged-in user is allowed to see, and reverse-proxies WHEP requests to MediaMTX.

Browsers only ever talk to nginx. MediaMTX's signaling port is bound to localhost inside the container's host network, so there is no way to bypass authentication by hitting MediaMTX directly.

When you click a camera in your browser:

1. Page sends a WHEP request to nginx (Basic Auth attached automatically).
2. Nginx checks your username's per-camera ACL — if you're not allowed, returns `403`.
3. If allowed, nginx forwards to MediaMTX, which opens the RTSP connection to your camera if it isn't already open.
4. MediaMTX negotiates a WebRTC peer connection with your browser, then streams video over UDP.
5. About 10 seconds after the last viewer disconnects from a camera, MediaMTX closes the RTSP connection to save bandwidth.

---

## Configuration guide

All settings live in `config.yaml`. Below is the complete schema with what every field does.

```yaml
network:
  # Required. The LAN IP address of the host running this stack. Advertised as
  # a WebRTC ICE candidate, so every viewer must be able to reach this address.
  # If you change it later, delete the certs/ folder so a fresh self-signed
  # cert is generated for the new address (or regenerate your mkcert cert).
  lan_ip: 192.168.1.10

  # Optional. A DNS name that also resolves to this host. Added to the TLS
  # certificate's "Subject Alternative Names" list so https://cameras.lan/
  # also works without a browser warning.
  hostname: cameras.lan

  # Optional. The text the browser shows in the username/password prompt.
  realm: "CamGrid"

  # Optional. Value for MediaMTX's `webrtcAllowOrigin` (Access-Control-Allow-Origin
  # on WHEP responses). Defaults to '*'. Safe by default because MediaMTX listens
  # only on 127.0.0.1 — all browser traffic is gated by nginx (Basic Auth +
  # per-camera ACLs). Set to a specific origin like 'https://192.168.1.10' for
  # defense in depth. Only a single origin is supported.
  webrtc_allow_origin: "*"

rtsp:
  # Required. Template for the RTSP URL of every camera.
  # ${RTSP_USER} and ${RTSP_PASS} are substituted from the .env file so the
  # secret credentials never appear in config.yaml.
  # {channel} is substituted per-camera from the cameras: list below.
  url_template: "rtsp://${RTSP_USER}:${RTSP_PASS}@192.168.1.20:554/cam/realmonitor?channel={channel}&subtype=1"

cameras:
  # Required. List of cameras you want to view. Names must be unique even
  # ignoring upper/lower case (Front and front count as the same name).
  # The name is used in URLs (/Front/whep), nginx variable names, and
  # per-user ACLs, so keep it
  # alphanumeric (letters and digits only — no spaces, no special characters).
  # Channel is whatever your camera or NVR uses to identify the stream;
  # most NVRs are 1-indexed.
  - { name: Front,    channel: 1 }
  - { name: Backyard, channel: 2 }
  - { name: Garage,   channel: 3 }
  - { name: Porch,    channel: 4 }

groups:
  # Optional. Named sets of cameras. Value is a list of camera names, or "*"
  # (quoted) for every camera — including cameras you add later.
  admins: "*"
  family: [Front, Backyard, Porch]
  delivery: [Front]

users:
  # Required. One entry per person who should be able to log in.
  # Usernames must be 1-32 chars, start with a letter/digit/underscore, and
  # contain only letters, digits, '_', '.', or '-'. They are substituted into
  # nginx config and htpasswd without escaping, so other characters are rejected.
  # Usernames must be unique ignoring upper/lower case; logging in is case-sensitive.
  - username: admin
    # bcrypt hash. Generate with: htpasswd -nB admin
    password_hash: "$2y$10$..."
    # Groups this user belongs to. They can view every camera in every group.
    groups: [admins]

  - username: alice
    password_hash: "$2y$10$..."
    groups: [family]

  - username: bob
    password_hash: "$2y$10$..."
    groups: [delivery]
    # Optional direct grants, added on top of the groups. A user with neither
    # groups nor cameras can log in but sees nothing.
    cameras: [Garage]
```

A user's effective cameras are the union of their direct `cameras` and the cameras of every group they're in. Tiles appear in that order: direct cameras first, then each group's cameras in the order the groups are listed. The render log (`docker compose logs config-render`) prints each user's resolved list.

After saving changes to `config.yaml`, restart the stack so the init container re-renders the configs:

```bash
docker compose up -d
```

(This is fast — `docker compose up -d` only restarts what changed.)

---

## Adding cameras and users

### Add a camera

1. Open `config.yaml`.
2. Append a new entry under `cameras:`:
   ```yaml
   cameras:
     - { name: Front,    channel: 1 }
     - { name: Backyard, channel: 2 }
     - { name: NewCam,   channel: 5 }   # ← new line
   ```
3. Add `NewCam` to the group(s) that should see it (or to individual users' `cameras:` lists). Groups set to `"*"` pick it up automatically.
4. `docker compose up -d`.

### Add a user

1. Generate a bcrypt password hash:
   ```bash
   htpasswd -nB alice
   ```
   Copy everything after the `:`.
2. Append to `users:` in `config.yaml`, putting her in a group and/or granting cameras directly:
   ```yaml
   groups:
     admins: "*"
     staff: [Front, Porch]

   users:
     - username: admin
       password_hash: "$2y$10$..."
       groups: [admins]
     - username: alice
       password_hash: "$2y$10$..."
       groups: [staff]                      # ← only the cameras Alice should see
   ```
3. `docker compose up -d`.

Alice will now log in with her own password and see only Front and Porch. If she tries to navigate directly to `/Backyard/whep`, nginx returns `403 Forbidden`.

To change what a whole set of people can see, edit the group's camera list once and re-run `docker compose up -d`.

### Remove a user / a camera

Delete the entry from `config.yaml`, then `docker compose up -d`. The next render produces a config that no longer mentions them.

---

## HTTPS and certificates

The browser **requires HTTPS** for the page to use Document Picture-in-Picture, clipboard, fullscreen, and other secure-context APIs. There's no plain-HTTP mode.

You have three options, from "just works" to "no warnings":

### Option 1 — Self-signed certificate (default, zero setup)

If the `certs/` folder is empty when you first run `docker compose up`, the init container automatically generates a self-signed certificate for `network.lan_ip` (plus `127.0.0.1`, `localhost`, and `network.hostname` if you set it).

Your browser will warn you the first time you visit. Click through it once per device — most browsers remember. **This is fine for a home or small office network you control.**

### Option 2 — `mkcert` local Certificate Authority (recommended)

[`mkcert`](https://github.com/FiloSottile/mkcert) creates a private Certificate Authority that you install on every device that will view the cameras. Once installed, certificates `mkcert` generates are trusted as if they were issued by a real CA — **no browser warnings ever**, and no editing of `hosts` files.

```bash
# On each device that will view the cameras (Linux/macOS/Windows):
brew install mkcert     # or: choco install mkcert  (Windows)
mkcert -install         # adds the local CA to the OS + Firefox trust stores

# On the server (once):
cd camgrid
mkcert -cert-file certs/cert.pem -key-file certs/key.pem 192.168.1.10 cameras.lan localhost 127.0.0.1
docker compose restart web
```

The cert is valid for ~825 days. Re-run `mkcert` and `docker compose restart web` to renew.

### Option 3 — Real CA-signed certificate (e.g. Let's Encrypt)

If you have a public DNS name pointing at your server and port 80/443 reachable from the internet, you can drop a real Let's Encrypt-issued certificate into `certs/cert.pem` + `certs/key.pem`. Setup is outside the scope of this README; tools like [`certbot`](https://certbot.eff.org/) or [`acme.sh`](https://github.com/acmesh-official/acme.sh) work fine — just point them at `certs/`. **Note:** exposing camera streams to the open internet is risky; consider a VPN like [Tailscale](https://tailscale.com/) or [WireGuard](https://www.wireguard.com/) instead.

---

## Daily operations

```bash
# View live logs (Ctrl+C to stop)
docker compose logs -f mediamtx
docker compose logs -f web

# Restart the whole stack (e.g. after editing config.yaml)
docker compose up -d

# Restart only one service
docker compose restart mediamtx     # after changing cameras
docker compose restart web          # after changing users

# Stop everything
docker compose down

# Update to the latest MediaMTX image
docker compose pull
docker compose up -d

# Check which cameras are currently connected
docker exec mediamtx wget -qO- http://127.0.0.1:9997/v3/paths/list
```

Edits to `web/index.html` are picked up live — just **reload the page in your browser**.

---

## Performance and limits

| Metric | Typical value |
| --- | --- |
| End-to-end glass-to-glass latency (LAN) | **200–800 ms** |
| CPU usage per camera (idle, no viewers) | 0% (stream is closed) |
| CPU usage per camera (one viewer, sub-stream 480p H.264) | < 1% on a Raspberry Pi 4 |
| RAM, full stack idle | ~150 MB |
| RAM, with 8 viewers connected | ~250 MB |
| Practical maximum camera count | **20+** on modest hardware; limited by LAN bandwidth, not CPU |
| Bandwidth per sub-stream | 200–800 kbps typical |
| Bandwidth per main stream (1080p) | 2–6 Mbps typical |

**Why so efficient?** Because there's no transcoding. MediaMTX takes the H.264 packets coming out of your camera and re-wraps them as WebRTC packets. CPU work is minimal — the heavy lifting is decoding, which happens in your browser using hardware acceleration.

**On-demand pulling:** if nobody is looking, no RTSP connection is open. Cameras can sleep, and bandwidth is zero.

---

## Security model

**What this protects against:**

- Anyone on your LAN who doesn't know the password can't see any cameras (HTTP Basic Auth on nginx). Nothing is answered before the password is verified — not the camera list, not who is allowed to see what; every request without valid credentials gets the same `401`.
- An authenticated user who only has access to camera A can't see cameras B, C, or D — even by manually constructing URLs (per-camera ACL in nginx, enforced at the `/<camera>/whep` reverse proxy). Only the exact paths `/<camera>/whep` and `/<camera>/whep/<session>` are accepted; encoded or `../`-style variants are rejected with `403`.
- MediaMTX's HTTP signaling port (8889), its API (9997) and its RTSP re-serve port (8554) are bound to localhost. Nobody on the LAN can hit them directly to bypass authentication. **Don't change `rtspAddress` to listen on the LAN** — MediaMTX doesn't ask RTSP viewers for a password, so anyone could open any camera in VLC. As a backstop, MediaMTX itself is configured to serve video only to localhost (i.e. to nginx), and every protocol the viewer doesn't use is switched off.
- `config.yaml` is validated strictly before anything starts: duplicate or case-colliding camera names and usernames, undefined groups/cameras, duplicate YAML keys and malformed password hashes stop the stack with a clear error instead of producing a subtly wrong ACL. Check `docker compose logs config-render` for `WARNING` lines too (typo'd keys, placeholder hashes, unused groups).
- HTTPS encrypts both the page and the WebRTC signaling traffic. Media flows over UDP/SRTP, also encrypted (DTLS-SRTP — automatic in WebRTC).

**What this does *not* protect against:**

- Anyone with administrative access to the Docker host has the keys to everything.
- HTTP Basic Auth sends a base64-encoded username/password on every request. If a network attacker can capture traffic AND your TLS is misconfigured or your CA is compromised, they can read credentials. **Don't expose this to the open internet** without an additional layer (VPN, mTLS, OAuth proxy).
- The viewer page is one big admin surface — there's no "audit log", no rate-limit on logins, no account lockout. For a hostile LAN, layer Fail2Ban or an HTTP-aware reverse proxy in front.
- Every logged-in user can see the *names* and online status of all cameras (the health indicator reads MediaMTX's path list), even ones they can't view. Don't put secrets in camera names.

UDP port 8189 (WebRTC media) stays open on the LAN — that's required for WebRTC to work. It's safe because the media stream's DTLS key fingerprint is exchanged inside the (authenticated) WHEP signaling response. An attacker who hasn't authenticated can't decrypt anything they send to that port.

---

## Troubleshooting

### Cameras appear in the grid but stay on "connecting…"

- **Check the cert.** Open `https://<lan_ip>/` and click through the warning if you're using a self-signed cert. WHEP requests fail silently if the cert isn't accepted yet.
- **Check that `network.lan_ip` in `config.yaml` is reachable from the viewing device.** Try pinging it. WebRTC ICE candidates use that exact address.
- **Check UDP 8189.** WebRTC media flows over UDP. If there's a firewall on the host or between the host and the viewer, allow UDP/8189.
- **MediaMTX logs:** `docker compose logs mediamtx`. If you see `[WebRTC] [session ...] closed: deadline exceeded`, ICE failed — usually a firewall or wrong `lan_ip`.

### "401 Unauthorized" no matter what password I type

- Confirm the hash in `config.yaml` was generated for that exact password. Regenerate with `htpasswd -nB <username>` and replace.
- The hash must start with `$2y$` or `$2b$` (bcrypt) or `$apr1$` (legacy Apache MD5, also supported). Plain SHA-1 or MD5 hashes won't work.

### "403 Forbidden" on one specific camera

- The user is authenticated but not in that camera's ACL. Check the `cameras:` list under the user in `config.yaml` and confirm the camera name matches exactly (case-sensitive).
- After editing, `docker compose up -d` so the nginx config is regenerated.

### No video and "401" on the WHEP request in browser dev tools

- Most often: `<video>` element couldn't reach the same origin to send Basic Auth. If you edited [web/index.html](web/index.html) to use absolute URLs (e.g. `http://host:port/<cam>/whep`), credentials don't flow. Use relative URLs (`/<cam>/whep`) — same as the page origin.

### MediaMTX says "stream not found" / "channel error"

- The RTSP URL is wrong. Test from the host with `ffprobe`:
  ```bash
  ffprobe "rtsp://USER:PASS@CAMERA_IP:554/your/path"
  ```
- For Dahua-style NVRs, check 0-indexed vs 1-indexed channels. Some firmware versions disagree.

### Tiles never appear at all (page is blank after login)

- Open browser DevTools → Network. Look at `/api/me`. It should return JSON listing the cameras you have access to. If it returns `{"cameras":""}`, the logged-in user is in `htpasswd` but has no entries in `users[].cameras` — add them.

---

## FAQ

**Is this free?**
Yes. MIT-licensed. No paid tier, no telemetry, no account.

**Will it work with my [insert camera brand]?**
If it has an RTSP URL — and it almost certainly does — yes. See [Camera compatibility](#camera-compatibility).

**Do I need internet access?**
No. After the initial Docker install, the entire system runs locally. Cameras, server, and viewers all talk on your LAN.

**Can I view this from outside my home?**
Not by default. The simplest safe way is a personal VPN like [Tailscale](https://tailscale.com/) — install it on your phone and on the server, and your phone can reach the camera server as if it were on your LAN. Tailscale is free for personal use.

**Does it record video?**
No. This is a live viewer only. If you want recording with motion detection, look at [Frigate](https://frigate.video/) or [Shinobi](https://shinobi.video/).

**How is this different from my camera's vendor app?**
Vendor apps usually phone home to the manufacturer's cloud, show ads, run slowly, lock advanced features behind subscriptions, and only work on a phone. This is a self-hosted browser dashboard with no cloud and no app store.

**How many cameras can it handle?**
Comfortably 20+ on a Raspberry Pi 4 with sub-streams. The bottleneck is your LAN bandwidth, not CPU.

**Can multiple people watch the same camera at once?**
Yes. MediaMTX opens one RTSP connection to the camera and fans it out to every viewer.

**Can I use this for an outdoor public-facing display?**
Yes — set up a kiosk-mode browser pointed at the page, store the credentials in the browser, and you're done. The "PiP All" feature is useful here.

**Does it support pan/tilt/zoom (PTZ) controls?**
Not currently. The page is read-only. PTZ would need a separate UI calling your camera's HTTP/ONVIF endpoint.

**Does it support 2-way audio?**
No. WebRTC supports it, but most IP cameras' RTSP streams do not include the return-audio channel — that's typically a vendor-specific feature.

**Why WebRTC instead of HLS?**
HLS is buffered — you'd see footage from 5–15 seconds ago. WebRTC is real-time — sub-second. For security cameras, that difference matters.

**Why not just open VLC on the RTSP URL?**
You can! But VLC isn't a browser, doesn't do multi-camera grids, doesn't have per-user authentication, and isn't usable from a phone.

**Is the source code easy to read?**
Yes. It's a single-page HTML/JS file ([web/index.html](web/index.html)), a templated nginx config, and a templated MediaMTX YAML. Under 1000 lines total.

---

## Comparison with other tools

| Tool | What it is | Best for | Compared to this |
| --- | --- | --- | --- |
| **This project** | Browser viewer + per-user ACLs | Watching cameras live across many devices, with multi-user access control | — |
| [Frigate](https://frigate.video/) | NVR with motion detection and object recognition (AI) | "Tell me when there's a person on the porch" | Frigate also records; this doesn't. Frigate has higher hardware needs (Coral TPU recommended). |
| [Shinobi](https://shinobi.video/) | Full-featured NVR | Recording with timeline scrubbing | More complex; heavier; targeted at "replace the NVR entirely". |
| [MotionEye](https://github.com/motioneye-project/motioneye) | Recorder built on motion(eye) | Cheap recording from many cameras | Higher latency; no WebRTC. |
| **MediaMTX standalone** | The streaming engine alone | DIY pipelines | This project IS MediaMTX plus auth + a viewer page — saves you a day of setup. |
| **VLC / browser-RTSP plugins** | Single-camera playback | Quick checks | No multi-camera grid; no auth; no remote viewing. |

---

## Architecture and design notes

For developers / contributors. Skip if you just want to use it.

**Why host networking?**
WebRTC ICE candidates advertise the address MediaMTX is bound to. If MediaMTX is in a bridged network, it advertises its internal container IP, which viewers cannot reach. Host networking puts MediaMTX directly on the host's LAN IP. The alternative is `webrtcAdditionalHosts: [<lan-ip>]` plus explicit UDP port mapping — workable but fragile.

**Why no-trickle ICE on the client?**
The client waits for `iceGatheringState === 'complete'` before sending its SDP offer. This is a single round-trip — simpler than trickle ICE and good enough for LAN-latency RTTs. Trickle ICE would add reconnect-loop complexity for no practical benefit.

**Why an init container instead of `envsubst` at run time?**
The nginx config needs nested loops (per-camera ACL maps cross-referenced with per-user permissions) that `envsubst` can't express. Jinja2 templates handle this cleanly. The init container runs once, produces files, exits — same pattern as Kubernetes initContainers.

**Why bind MediaMTX to localhost?**
Defense in depth. The per-camera ACL enforcement is in nginx; if MediaMTX were reachable on the LAN, an attacker could bypass it by hitting WHEP directly on MediaMTX's port. Localhost binding makes that impossible without a privilege escalation on the host.

**Why is `sourceOnDemand` set on every path?**
So MediaMTX doesn't keep RTSP sessions open when nobody's looking. Cameras can sleep their encoders, LAN bandwidth drops to zero, and the host CPU does nothing. The downside is a ~1-second delay when first opening a tile; the upside is a multi-camera system that's idle 95% of the time.

**Why bcrypt and not Argon2 / scrypt?**
nginx's `auth_basic` understands bcrypt and Apache's `$apr1$` MD5. Bcrypt is fine for HTTP Basic Auth on a LAN; the threat model isn't an offline cracking attack on a leaked database.

**File layout:**

```
camgrid/
├── config.yaml                  # YOU edit this (gitignored)
├── .env                         # YOU edit this (gitignored)
├── docker-compose.yml           # YOU edit this (gitignored) — per-deploy tweaks
├── config.example.yaml          # template, committed
├── .env.example                 # template, committed
├── docker-compose.yml.example   # template, committed
├── render/
│   ├── Dockerfile           # builds the init container
│   └── render.py            # validates config, renders templates, makes self-signed cert
├── templates/
│   ├── mediamtx.yml.j2      # Jinja2 template -> runtime/mediamtx.yml
│   ├── nginx.conf.j2        # Jinja2 template -> runtime/nginx.conf
│   └── htpasswd.j2          # Jinja2 template -> runtime/htpasswd
├── web/
│   └── index.html           # the viewer page (single HTML file, no build step)
├── runtime/                 # generated configs (gitignored)
└── certs/                   # TLS material (gitignored)
```

---

## Contributing

Issues and pull requests welcome. Especially valuable:

- Additional RTSP URL templates for cameras / NVRs I haven't documented above.
- Translations of the page UI.
- Optional add-on stacks (Frigate integration, MediaMTX recording, Tailscale sidecar, Home Assistant integration).
- Bug reports with `docker compose logs` excerpts attached.

Before opening a PR, please:

1. Run `docker compose up -d` from a fresh clone of your branch and confirm the smoke test passes.
2. Keep `config.example.yaml` in sync with any new schema fields.
3. Document new fields in the [Configuration guide](#configuration-guide) section.

---

## License

Released under the [MIT License](LICENSE). Use it however you want, including commercially. Attribution appreciated but not required.

---

## Keywords

For anyone searching: **self-hosted IP camera viewer, RTSP to WebRTC browser, Dahua web viewer, Hikvision browser viewer, Reolink HTML5 viewer, multi-camera grid dashboard, low-latency CCTV browser, MediaMTX WHEP, Docker IP camera, LAN camera streaming, browser-based RTSP player, home security camera dashboard, NVR sub-stream viewer, IP camera HTML5 grid, private CCTV without cloud, Picture-in-Picture security camera, mobile-friendly camera dashboard, multi-user IP camera access control.**
