# GUKO

[![Docker Image](https://img.shields.io/badge/ghcr.io-guko-blue?logo=docker)](https://github.com/shui1iao/GUKO/pkgs/container/guko)
[![License: MIT + AGPL](https://img.shields.io/badge/License-MIT%20%2B%20AGPL-blue.svg)](NOTICE-STREAM.md)

[中文](README.md) | **English**

**A lightweight VPS / server management Telegram Bot: server status dashboard, SSH login management, common diagnostics, and protocol management entries.**

> Open a private chat with the Bot to view server lists, status details, traffic, and resource usage. Add servers, test SSH, and run IP quality, NodeQuality, TCPQuality, streaming unlock, NextTrace, GB5, Kat SS, Kat AnyTLS, Snell, and other common checks from Telegram.
> Whitelist mode is enabled by default, making it suitable for self-hosting.

---

## 🎯 Features

- **Server dashboard**: View online count, CPU / memory / disk usage, traffic, realtime network speed, and system information.
- **Add servers from Telegram**: Supports single-server add, batch import, edit, delete, and SSH connectivity tests.
- **Flexible SSH authentication**: Supports inherited default keys, per-server keys, existing key paths, uploaded / pasted private keys, and password login.
- **Common test shortcuts**: Supports IP quality, NodeQuality, TCPQuality, streaming unlock checks, NextTrace, GB5, and more.
- **IP / domain tools**: Supports IPPure official images and bgp.tools BGP route images.
- **Safe defaults**: Whitelist mode is required; GUKO focuses on common tests and does not provide a general remote command execution feature.
- **Docker-friendly deployment**: Includes Docker Compose, Makefile, and initialization script.

---

## 🚀 Quick Start

Prepare first:

1. Create a Bot via [@BotFather](https://t.me/BotFather) and get `BOT_TOKEN`.
2. Use [@userinfobot](https://t.me/userinfobot) or [@RawDataBot](https://t.me/RawDataBot) to get your numeric Telegram user ID.

Two deployment methods are available. **Docker Compose is recommended**.

### Method 1: Docker Compose (recommended, no git clone)

```bash
mkdir -p guko && cd guko
base=https://github.com/shui1iao/GUKO/releases/latest/download
curl -fL --remote-name-all "$base/install.sh" "$base/default.env.example" "$base/docker-compose.example.yml"
cp docker-compose.example.yml docker-compose.yml
bash install.sh

nano .env
docker compose pull
docker compose up -d
docker compose logs -f
```

`install.sh` only creates missing files and directories. It never overwrites or moves anything and can be run again. If you use SSH keys, put the private key in `data/keys/` (default name `id_ed25519`).

> Already running GUKO? The older directory layout is still supported. Go to [Upgrade](#upgrade) and do not switch to this Compose file.

`docker-compose.yml` explicitly sets `name: guko`, so Docker / DockUP and other management panels show the project as `guko` instead of deriving a random name from the deployment directory.

Only these values need to be changed in the minimal config first:

```env
BOT_TOKEN=replace-me
ALLOWED_USERS=123456789
ADMIN_USERS=123456789
```

After startup, send `/addserver` to the Bot to add your first server.


### Method 2: Source build (development)

```bash
git clone https://github.com/shui1iao/GUKO.git
cd GUKO
make init
nano .env
make up
make logs
```

`make up` builds `guko:local` from this checkout and runs it. It never pulls or runs the released image. To build only, use `make build`, which is the same as:

```bash
docker build -f telegram-bot/Dockerfile -t guko:local .
```

Local builds need no extra arguments; the version comes from `version.txt`.

---

## 💬 Usage

### Open dashboard

Send this to the Bot in a private chat:

```text
/start
```

The Bot will show the GUKO dashboard. Tap a server to view details.

### Add servers

Tap **➕ Add Server**, or send:

```text
/addserver
```

#### Add one server

Choose **Add single server**, then send:

```text
name IP [port] [user]
```

Examples:

```text
hk-01 203.0.113.10 22 root
jp-01 203.0.113.20:2222 debian
```

Then the Bot will ask for the login method:

- **Use default key / config**: Use `GUKO_DEFAULT_KEY` or `defaults.ssh.key` from `servers.json`.
- **Use existing key path**: Send a path such as `/data/keys/id_ed25519`.
- **Upload / paste a new private key**: Send SSH private key text, or upload a private key file. The Bot saves it to `/data/keys/`, sets permission to `600`, and tries an SSH login test.
- **Use password**: Send SSH password. The Bot saves the config and tries a login test.
- **Skip the login test**: Saves the server without a login test. The Bot still connects once over SSH to detect IPv6.

A missing port or user is inherited from the defaults.

After adding, test with buttons or commands:

```text
/testssh hk-01
/testall
```

The server detail page also supports **Edit** and **Delete**. Delete requires confirmation and only removes local Bot configuration; it does not touch the remote machine.

- Existing server IDs never change. New servers get IDs that are never reused, so old buttons cannot reach a server added later.
- A new server whose name, alias, ID, or SSH address and port conflicts with an existing one is rejected. It is never merged or overwritten. Use **Edit** to change an existing server.
- An add operation is valid for 10 minutes and only for the user who started it.

#### Batch import

Choose **Batch import**. The Bot will ask:

1. Whether all servers use the same SSH port, or each line includes its own port.
2. Whether all servers use the same key, same password, per-line auth, or no login test.

The batch is saved as a whole: if any line is invalid or conflicts with an existing server, nothing is written. Quote fields that contain spaces.

With a shared port, do not write a port on each line:

```text
hk-01 203.0.113.10 root
jp-01 203.0.113.20 debian
sg-01 203.0.113.30 root
```

If choosing per-line ports:

```text
hk-01 203.0.113.10 22 root
jp-01 203.0.113.20 2222 debian
sg-01 203.0.113.30:53580 root
```

If choosing per-line auth:

```text
hk-01 203.0.113.10 22 root key:/data/keys/hk_ed25519
jp-01 203.0.113.20 2222 debian password:your-password
```

> Passwords / private keys sent through Telegram pass through Telegram cloud. Use a private Bot and restrict `ALLOWED_USERS`.

### Commands

- `/start`, `/help` — Open the GUKO dashboard
- `/list` — Show server list
- `/status` — Show overview
- `/addserver` — Add / batch import servers (admin)
- `/testssh <name/IP/ID/alias>` — Test SSH for one server (admin)
- `/testall` — Batch test SSH (admin)
- `/exportconfig` — Export sanitized config (admin)
- `/info <name/IP/ID/alias>` — Show single-server details
- `/jobs` — Show background jobs
- `/history <name/IP/ID/alias>` — Show test history
- `/ip <IPv4 or domain>` — IPPure / BGP tools
- `/nexttrace <server> [target]` — Route tracing; the default target is `1.1.1.1`
- `/version` — Show the version

Exact names win. A partial name works only when it identifies exactly one server; if several match, the result is "not found", so use the ID instead.

### "Button expired" messages

Buttons expire after 24 hours. They also stop working after the Bot restarts, or after a server's name, address, port, or user changes, so an old message cannot act on the wrong machine. Send `/list` to open a new panel.

---

## ⚙️ Configuration

See [.env.example](.env.example) for a full example. Only `BOT_TOKEN` and `ALLOWED_USERS` are required.

| Variable | Required | Default | Description |
|---|---:|---|---|
| `BOT_TOKEN` | Yes | - | Telegram Bot Token |
| `ALLOWED_USERS` | Yes | - | Allowed Telegram numeric user IDs, comma-separated |
| `ADMIN_USERS` | No | `ALLOWED_USERS` | Admin IDs; can add, edit, delete, and test servers. They must also be in `ALLOWED_USERS` |
| `DATA_DIR` | No | `/data` | Container data directory |
| `GUKO_INV` | No | `/data/servers.json` | Server inventory path |
| `MEDIA_DIR` | No | `/data/media` | Image and report output directory |
| `TMP_DIR` | No | `/data/tmp` | Temporary directory |
| `KEYS_DIR` | No | `/data/keys` | SSH private key storage directory |
| `GUKO_DEFAULT_USER` | No | `root` | Default SSH user |
| `GUKO_DEFAULT_PORT` | No | `22` | Default SSH port |
| `GUKO_DEFAULT_KEY` | No | `/data/keys/id_ed25519` | Default SSH private key path |
| `ENABLE_BGP` | No | `true` | Enable BGP image feature |
| `ENABLE_IPPURE` | No | `true` | Enable IPPure image feature |
| `ENABLE_IPQ` | No | `true` | Enable IP quality feature |
| `ENABLE_NQ` | No | `true` | Enable NodeQuality feature |
| `ENABLE_TCPQ` | No | `true` | Enable TCPQuality carrier quality, return-path, international, and speed-test entries |
| `ENABLE_GB5` | No | `true` | Enable GB5 feature |
| `ENABLE_STREAM` | No | `true` | Enable streaming unlock checks |
| `ENABLE_NEXTTRACE` | No | `true` | Enable NextTrace |
| `ENABLE_SS` | No | `true` | Enable Kat SS view / confirmed install |
| `ENABLE_ANYTLS` | No | `true` | Enable Kat AnyTLS view / confirmed install |
| `ENABLE_SNELL` | No | `true` | Enable Snell |
| `HISTORY_JSON` | No | `/data/history.json` | Test history file |
| `RESULTS_DIR` | No | `/data/results` | Original output and images of each job |
| `HISTORY_LIMIT` | No | `500` | Number of new history records to keep; records from before the upgrade and the latest complete results are not affected |
| `GUKO_MAX_RUNNING_JOBS` | No | `16` | Maximum number of background jobs running at once |
| `GUKO_STORAGE_WARN_MIB` | No | `0` | Storage warning threshold in MiB; `0` disables it |
| `GUKO_RESULT_RETENTION_DAYS` | No | `0` | Days before result files are cleaned up; `0` keeps them |
| `GUKO_BACKUP_RETENTION_DAYS` | No | `0` | Days before inventory backups are cleaned up; `0` keeps them |
| `CHECKPLACE_TERMINAL_FONT` | No | `/data/fonts/xyBarNQ.ttf` | Font for IP quality / NodeQuality images, see [Fonts](#fonts) |
| `GUKO_IMAGE` | No | `ghcr.io/shui1iao/guko:latest` | Image used by Compose; can be pinned to a version |
| `GUKO_SOURCE_URL` | No | built into the image | Source URL to offer when you deploy a modified version |
| `BGP_FETCH` | No | `/app/tools/bgp_fetch.py` in the image | BGP image helper script path |
| `IPPURE_DOWNLOAD` | No | `/app/tools/download_ippure.js` in the image | IPPure download script path |
| `ALLOW_INSECURE_STARTUP` | No | `false` | Skip security startup checks for development / migration |

> `BOT_TOKEN` and `ALLOWED_USERS` are required. Do not commit real `.env` files.

**Feature switches**: when an `ENABLE_*` variable is `false`, new jobs for that feature are refused from buttons, old buttons, and commands. The entry is not just hidden. Jobs already running are not cancelled. After editing `.env`, run `docker compose up -d` to recreate the container; `restart` does not reload it.

**Version**: the version comes from build information in the image. A `GUKO_VERSION` left in an old `.env` has no effect and can be removed.

---

## 🛠 Operations

### Directory layout

New installs mount one data directory:

```text
guko/
├── docker-compose.yml
├── .env
├── fonts/             # your own fonts (mounted read-only)
└── data/              # mounted at /data
    ├── servers.json   # private inventory; backed up to servers.json.bak-* before changes
    ├── history.json   # test history
    ├── results/       # results of each job
    ├── keys/          # SSH private keys
    ├── media/         # images
    └── tmp/           # temporary files and SSH host keys (ssh_known_hosts)
```

**The older layout is still supported and needs no migration.** If your Compose file mounts `./servers.json`, `./history.json`, `./keys`, `./media`, `./results`, and `./tmp` separately, keep it. The reference file is [docker-compose.legacy.example.yml](docker-compose.legacy.example.yml).

Notes for the older layout:

- Do not replace your Compose file with the new `docker-compose.example.yml`. It reads `./data` and would not see your existing inventory and history.
- `history.json` must be a file. If the Bot stops with a history storage error (`历史存储检查失败`), check whether Docker created it as an empty directory. If so, repair it:

  ```bash
  docker compose down
  rmdir history.json              # only removes an empty directory
  printf '[]\n' > history.json
  docker compose up -d
  ```

- Keep the `./results` mount. It also holds the list of unfinished jobs and the copy made before each history write (`results/.guko-jobs/`).
- With single-file mounts, the inventory backups `servers.json.bak-*` exist only inside the container and are lost when it is recreated. Back up `servers.json` yourself.

### Common commands

```bash
cd <install-dir>
docker compose ps
docker compose logs -f
docker compose restart
docker compose down
```

In a source checkout you can use `make up`, `make logs`, `make restart`, and `make down`. The Makefile picks the layout from the files on disk. To use your own Compose file, add `COMPOSE_YML=docker-compose.yml`.

### Upgrade

Back up `.env`, the inventory, history, and keys first. The steps are the same for both layouts. Keep your current `docker-compose.yml`:

```bash
cd <install-dir>
docker compose pull
docker compose up -d
```

For source deployments, run `git pull && make up`. If you started GUKO directly with the repository's `docker-compose.example.yml`, use `docker-compose.legacy.example.yml` after updating.

Buttons in old messages stop working after an upgrade. Send `/list` to open a new panel.

`latest` only moves after the image, source archive, and GitHub Release of the same version are all ready. To pin a version, set `GUKO_IMAGE=ghcr.io/shui1iao/guko:vX.Y.Z` in `.env`; with an older Compose file, change `image:` directly.

### Interrupted jobs and disk space

- When the Bot restarts, unfinished jobs are marked as interrupted. Check the remote state yourself; nothing is retried automatically.
- If the history file is damaged or unreadable, the Bot refuses to start and keeps the file. It never replaces it with an empty history.
- No results or backups are deleted by default. If you set retention days, only files created after that are cleaned up. Results still referenced by history and the newest inventory backup are always kept.

---

## 🧾 Batch add via config file

It is recommended to put shared defaults under `defaults.ssh`, and only override differences per server:

```json
{
  "defaults": {
    "ssh": {
      "user": "root",
      "port": 22,
      "key": "/data/keys/id_ed25519"
    }
  },
  "servers": [
    {
      "name": "hk-01",
      "host": "203.0.113.10"
    },
    {
      "name": "jp-01",
      "host": "203.0.113.20",
      "ssh": {
        "user": "debian",
        "port": 2222,
        "key": "/data/keys/jp_ed25519"
      }
    },
    {
      "name": "sg-password",
      "host": "203.0.113.30",
      "ssh": {
        "auth": "password",
        "password": "change-me"
      }
    }
  ]
}
```

Legacy format is still supported:

```json
{
  "name": "legacy",
  "host": "203.0.113.40",
  "user": "root",
  "port": 53580,
  "key": "/data/keys/server_key"
}
```

Key paths are paths inside the container. The running Bot also writes this file, so stop the container before editing it by hand, and keep existing `id` and `guko_id_sequence` fields.

Check it from the command line:

```bash
docker compose exec guko-bot python /app/guko.py list
docker compose exec guko-bot python /app/guko.py health
docker compose exec guko-bot python /app/guko.py run hk-01 'hostname'
```

`run` returns the exit code of the remote command. To run `./guko.py` outside the container, set `GUKO_INV` to the inventory path.

You can also export sanitized config from the Bot:

```text
/exportconfig
```

---

## 🧩 Optional tools

IPQuality and NodeQuality default to IPv4 only. Add/import detects IPv6 once and persists the address, availability, reason, and timestamp. Menus, selection, and start callbacks read saved state without SSH probes. Saved availability enables dual-stack; saved unavailability hides it with a reason. Actual tests refresh capability within the same SSH invocation. If IPv6 is confirmed disabled or no global address remains, the stale address is cleared and the result explicitly reports missing IPv6 and the updated server state. IPv4 tests can rediscover restored IPv6; SSH/probe command failures, timeouts, and invalid responses never erase known addresses. IPQuality retains both independent reports, including URL-less IPv6 Lite, and preserves partial results on timeout.

About each tool:

| Tool | Notes |
|---|---|
| IP quality | Completes only after the upstream program exits and a full report is confirmed. A missing report in dual-stack mode is stated clearly. |
| NodeQuality | Temporary download errors are retried a limited number of times, and component scripts are checked before they run. Each selected component is verified afterwards; missing or unverifiable results are never shown as success. It is not rerun or uploaded again automatically. |
| TCPQuality | Five entries: carrier quality, return path, international, carrier speed test, and complete test. Entries without a protocol choice start immediately. The speed and complete tests use a lot of traffic. CERNET is not included. |
| Streaming | Uses the latest official Service Unlock release (v0.5.13 or later). The whole report uses IPv4, and the exit region is detected automatically. |
| GB5 | Uses the newest Geekbench 5 listed on the official site. If the site requires a Cloudflare check and the list cannot be read, the final version 5.5.1 is downloaded directly from the official CDN. Any other error stops the job. Geekbench 6 is never used. |
| NextTrace | Uses the latest official release in a temporary directory. Nothing is installed system-wide. |
| IPPure | Sends the image only after confirming the target, a loaded score, and a hidden IP. |
| BGP image | Accepts only a complete IPv4 address or domain. A domain is resolved once and that address is used. |
| Kat SS / AnyTLS | Read-only by default. Installation needs a separate confirmation, see below. |
| Snell | Shows the configuration, or installs Snell if it is missing. The configuration, port, and version are verified afterwards; connectivity is not. |

Once a test has finished, a failure to render, save, or send its image is reported separately and does not turn the result into a failure.

### Kat SS / AnyTLS

- Viewing only reads files and service state. It does not run Kat on the server or change anything. The output is what the configuration files contain, not proof of a working connection.
- **Read-only, no installation**: the older layout with one service per protocol, standalone Kat instances, and servers with traces of old backends or unclear ownership. For the older layout, run `kat manage migrate` on the server first (Kat 0.9.0 or later). GUKO never migrates it for you.
- **New installation** needs root, Linux amd64, systemd, and `bash`, `curl`, `sha256sum`, `mktemp`, `timeout`, and `flock` on the server. If anything is missing, it stops. It never installs dependencies or upgrades an existing kernel.
- A confirmation is valid for 10 minutes and only for the same user, chat, server, and protocol. If the server address or remote configuration changes, confirm again.
- If the connection drops during installation, the result is reported as unknown and checked once, read-only. It is never reinstalled automatically.

### Fonts

IP quality and NodeQuality images need the font `xyBarNQ.ttf`, which you supply in `fonts/`. It is not in the image; make sure you are authorized to use it. Without it, tests still run but no image is produced. Streaming, NextTrace, and GB5 images use fonts included in the image. See [RENDERING.md](telegram-bot/RENDERING.md).

### Nezha sync (experimental, off by default)

See [optional/README.md](optional/README.md). It only adds and updates entries that came from Nezha. It never deletes servers or changes manually added servers or saved SSH destinations.

---

## 🧩 Run without Docker (development)

Requires Python 3.13, `openssh-client`, and `sshpass`. Images also need Node.js 24, Playwright 1.59.1, Chromium, `librsvg2-bin`, and the DejaVu and Noto CJK fonts; the [Dockerfile](telegram-bot/Dockerfile) is the reference. The program does not read `.env` by itself or download missing tools.

```bash
git clone https://github.com/shui1iao/GUKO.git
cd GUKO
python3 -m venv .venv
. .venv/bin/activate
pip install -r telegram-bot/requirements.txt
bash install.sh
nano .env

set -a; . ./.env; set +a
export DATA_DIR="$PWD/data"
export GUKO_INV="$DATA_DIR/servers.json" HISTORY_JSON="$DATA_DIR/history.json"
export RESULTS_DIR="$DATA_DIR/results" MEDIA_DIR="$DATA_DIR/media" TMP_DIR="$DATA_DIR/tmp" KEYS_DIR="$DATA_DIR/keys"
export GUKO_DEFAULT_KEY="$DATA_DIR/keys/id_ed25519" CHECKPLACE_TERMINAL_FONT="$PWD/fonts/xyBarNQ.ttf"
export RENDER_CHECKPLACE="$PWD/telegram-bot/render_checkplace.py"
export BGP_FETCH="$PWD/telegram-bot/tools/bgp_fetch.py" IPPURE_DOWNLOAD="$PWD/telegram-bot/tools/download_ippure.js"
PYTHONPATH="$PWD" python3 telegram-bot/bot.py
```

Syntax check:

```bash
make check
```

---

## 🔐 Privacy

- The repository does not contain any Bot Token, real user ID, server password, or private key.
- `.env`, `data/`, `fonts/`, and the inventory, history, key, and result paths of the older layout are ignored by Git. Do not commit real configuration.
- Whitelist mode is enabled by default. The Bot refuses to start when allowed users are not configured.
- IPPure, bgp.tools, NodeQuality, TCPQuality, Service Unlock streaming checks, and similar features will access corresponding third-party services. Streaming uses fixed anonymous probes and at most two HTTPS country sources for auto scheduling; no account credentials or old upstream script execution. TCPQuality report-producing modes upload results to `tcpquality.ibsgss.uk` to generate a public report; route-only mode does not upload a report.
- Deleting a server only removes local Bot configuration. It does not delete or reinstall the remote machine.

## License

Original portions are MIT. The unified streaming integration and related changes are AGPL-3.0-only, so the image as a whole is not MIT-only. See [NOTICE-STREAM.md](NOTICE-STREAM.md).

**Corresponding source**: every [Release](https://github.com/shui1iao/GUKO/releases) includes the full source of that version as `guko-vX.Y.Z-source.zip`, with `SHA256SUMS`. The image label `org.opencontainers.image.revision` records the exact commit. If you offer a modified version as a remote service, you must provide the source you actually run and set `GUKO_SOURCE_URL`.

## Development and releases

- Tool sources, checks, and safety limits are described in [EXECUTOR.md](EXECUTOR.md) (Chinese).
- Multi-platform build: `docker buildx build --platform linux/amd64,linux/arm64 -f telegram-bot/Dockerfile .`
- When you add a Python module to the repository root, update `scripts/runtime_modules.txt` and the Dockerfile `COPY`. Tests check that they match.
- `python scripts/build-source.py --commit <commit>` builds the release source archive only from the Git objects of that commit. Without arguments it writes `-dev-source.zip` from the working tree, which must not be published as release source.
- Offline tests need the dependencies in the image. Build the test program first:

  ```bash
  CGO_ENABLED=0 go build -o tests/native-fixture tests/native_fixture.go
  python -m unittest discover -s tests -v
  ```

- Release order: CI passes for the exact commit on `main` → version tag is pushed → version and commit are checked, and assets are built and verified → multi-platform image is built → GitHub Release is created → `latest` moves last. An existing Release is never overwritten, and publishing never deploys to any instance.
