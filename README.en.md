## v0.7.9 — Kat built-in management

Kat SS/AnyTLS read a single `kat.service` / `/etc/kat/config.json`, including
additional named inbounds, while retaining legacy read-only support. Mixed layouts
fail closed. New installation uses Kat-Server ≥0.9.0 built-in `kat manage`, validated
by actual capabilities rather than a version allowlist. Remote Python is not required.

每次新任务仍查官方最新、冻结同次资产与源码/hash；普通版本/检测项/地区字段/标题与布局变化不再依赖GUKO白名单或业务复刻。Stream接受稳定`guko-unified-v1` machine信封，安全渲染原terminal并保存原JSON，不重算结论/Unknown/国家。其它工具保必要CLI/报告安全，提取失败完整原文兜底；Kat按受支持配置shape和真实CLI而非普通版本门禁，所有TLS/确认/竞态/不能升级已有核边界保。GB5仍5系，无法确认官方latest5则停。详细逐入口表见[EXECUTOR.md](EXECUTOR.md)。

Ordinary upstream versions/catalogues/layouts no longer need a bot adapter. Actual execution/transport protocol or safety failures still stop, never reuse an older release. Original reports/history/source offers are retained. New stream jobs request `--machine --family 4 --timeout 6 --workers 4` for whole-report IPv4, without adding family/region menus. Publication requires the official Service Unlock v0.5.13 supporting `--family`; v0.5.12 does not support it, and there is no `--extra-family` or legacy-stack fallback. Publishing is **not** deployment and does not switch any running instance.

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
mkdir -p guko/keys guko/media guko/results guko/tmp
cd guko

curl -Lo docker-compose.yml https://github.com/shui1iao/GUKO/releases/latest/download/docker-compose.example.yml

cat > .env <<'EOF'
BOT_TOKEN=replace-me
ALLOWED_USERS=123456789
ADMIN_USERS=123456789
DATA_DIR=/data
GUKO_INV=/data/servers.json
MEDIA_DIR=/data/media
TMP_DIR=/data/tmp
KEYS_DIR=/data/keys
GUKO_DEFAULT_USER=root
GUKO_DEFAULT_PORT=22
GUKO_DEFAULT_KEY=/data/keys/id_ed25519
# Optional: prefer Kulin/Komari panel GeoIP results for region detection
KULIN_BASE_URL=
KULIN_USERNAME=
KULIN_PASSWORD=
KULIN_API_CACHE_TTL=300
ENABLE_BGP=true
ENABLE_IPPURE=true
ENABLE_IPQ=true
ENABLE_NQ=true
ENABLE_TCPQ=true
ENABLE_GB5=true
ENABLE_STREAM=true
ENABLE_NEXTTRACE=true
ALLOW_INSECURE_STARTUP=false
EOF

cat > servers.json <<'EOF'
{
  "defaults": {
    "ssh": {
      "user": "root",
      "port": 22,
      "key": "/data/keys/id_ed25519"
    }
  },
  "servers": []
}
EOF

nano .env
docker compose pull
docker compose up -d
docker compose logs -f
```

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
cp .env.example .env
cp servers.example.json servers.json
mkdir -p keys media tmp
nano .env
docker build -f telegram-bot/Dockerfile -t guko:local .
docker run -d --name guko-bot --restart unless-stopped \
  --env-file .env \
  -v ./servers.json:/data/servers.json \
  -v ./keys:/data/keys \
  -v ./media:/data/media \
  -v ./tmp:/data/tmp \
  guko:local
docker logs -f guko-bot
```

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
- **Save only, skip test**: Only write the server record. You can add authentication later.

After adding, test with buttons or commands:

```text
/testssh hk-01
/testall
```

The server detail page also supports **Edit** and **Delete**. Delete requires confirmation and only removes local Bot configuration; it does not touch the remote machine.

#### Batch import

Choose **Batch import**. The Bot will ask:

1. Whether all servers use the same SSH port, or each line includes its own port.
2. Whether all servers use the same key, same password, per-line auth, or import without testing.

Common batch format:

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

- `/start` — Open GUKO dashboard
- `/list` — Show server list
- `/status` — Show overview status
- `/addserver` — Add / batch import servers
- `/testssh <name/IP/ID/alias>` — Test SSH for one server
- `/testall` — Batch test SSH
- `/exportconfig` — Export sanitized config
- `/info <name/IP/ID/alias>` — Show single-server details
- `/health` — Read-only health check
- `/jobs` — Show background jobs
- `/ip <IPv4 or domain>` — IPPure / BGP tools
- `/nexttrace <server> <target>` — Route tracing

---

## ⚙️ Configuration

`.env` example:

```env
BOT_TOKEN=replace-me
ALLOWED_USERS=123456789
ADMIN_USERS=123456789
DATA_DIR=/data
GUKO_INV=/data/servers.json
MEDIA_DIR=/data/media
TMP_DIR=/data/tmp
KEYS_DIR=/data/keys
GUKO_DEFAULT_USER=root
GUKO_DEFAULT_PORT=22
GUKO_DEFAULT_KEY=/data/keys/id_ed25519
ENABLE_BGP=true
ENABLE_IPPURE=true
ENABLE_IPQ=true
ENABLE_NQ=true
ENABLE_TCPQ=true
ENABLE_GB5=true
ENABLE_STREAM=true
ENABLE_NEXTTRACE=true
ALLOW_INSECURE_STARTUP=false
```

| Variable | Required | Default | Description |
|---|---:|---|---|
| `BOT_TOKEN` | Yes | - | Telegram Bot Token |
| `ALLOWED_USERS` | Yes | - | Allowed Telegram numeric user IDs, comma-separated |
| `ADMIN_USERS` | No | `ALLOWED_USERS` | Admin IDs; can add / delete servers and use high-risk features |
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
| `BGP_FETCH` | No | `/data/tools/bgp_fetch.py` | BGP image helper script path |
| `IPPURE_DOWNLOAD` | No | `/data/tools/download_ippure.js` | IPPure download script path |
| `ALLOW_INSECURE_STARTUP` | No | `false` | Skip security startup checks for development / migration |

> `BOT_TOKEN` and `ALLOWED_USERS` are required. Do not commit real `.env` files.

---

## 🛠 Operations

Persistent data lives in the installation directory:

```text
GUKO/
├── docker-compose.example.yml
├── .env
├── servers.json       # private server inventory
├── keys/              # SSH private keys
├── media/             # report images / output files
└── tmp/               # temporary files
```

Common commands:

```bash
cd <install-dir>
docker compose ps
docker compose logs -f
docker compose restart
docker compose down
```

Upgrade:

```bash
cd <install-dir>
git pull
docker compose pull
docker compose up -d
```

Or use Makefile:

```bash
make up
make logs
make restart
make down
```

---

## 🧾 Batch add via config file

It is recommended to put shared defaults under `defaults.ssh`, and only override differences per server:

```json
{
  "defaults": {
    "ssh": {
      "user": "root",
      "port": 22,
      "key": "~/.ssh/id_ed25519"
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
        "key": "~/.ssh/jp_ed25519"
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

Test after batch import:

```bash
./guko.py list
./guko.py run hk-01 'hostname'
```

You can also export sanitized config from the Bot:

```text
/exportconfig
```

---

## 🧩 Optional tools

IPQuality and NodeQuality default to IPv4 only. Add/import detects IPv6 once and persists the address, availability, reason, and timestamp. Menus, selection, and start callbacks read saved state without SSH probes. Saved availability enables dual-stack; saved unavailability hides it with a reason. Actual tests refresh capability within the same SSH invocation. If IPv6 is confirmed disabled or no global address remains, the stale address is cleared and the result explicitly reports missing IPv6 and the updated server state. IPv4 tests can rediscover restored IPv6; SSH/probe command failures, timeouts, and invalid responses never erase known addresses. IPQuality retains both independent reports, including URL-less IPv6 Lite, and preserves partial results on timeout.

GUKO can enable IP quality, NodeQuality, TCPQuality, streaming unlock checks, NextTrace, GB5, BGP images, IPPure images, and other tools as needed. The streaming entry uploads and SHA256-verifies the official latest Service Unlock standalone binary frozen with same-release checksums and full source through existing SSH authentication, then runs it once with default actual-exit-country auto selection. Failure/unmapped country selects global with a reason. Its single-frame PNG and JSON are from one measurement; no legacy RRC/supplement tasks or remote runtime installation. The whole report, native/extra checks and exit-country detection use IPv4 through `--family 4`, requiring official CLI v0.5.13; v0.5.12 is unsupported and there is no `--extra-family` fallback. Complete exit1/Unknown reports are valid, with renderer/storage/delivery errors separate from probe results. Legacy two-image history is retained. TCPQuality is organized into five task-focused entries: carrier quality, return path, international connectivity, carrier speed test, and complete test. Carrier quality and return-path checks support IPv4 or IPv6 when configured; international connectivity uses IPv4 as supported upstream. Speed-test and complete-test entries show a traffic warning and require confirmation to prevent accidental runs. The complete test runs carrier IPv4/IPv6, international connectivity, and carrier speed tests; CERNET checks are excluded. Report-producing modes upload results to `tcpquality.ibsgss.uk`, while return-path mode sends text directly. Related buttons can be disabled with environment variables.

---

## 🧩 Source run (development)

```bash
git clone https://github.com/shui1iao/GUKO.git
cd GUKO
python3 -m venv .venv
. .venv/bin/activate
pip install -r telegram-bot/requirements.txt
cp .env.example .env
cp servers.example.json servers.json
nano .env
python3 telegram-bot/bot.py
```

Syntax check:

```bash
make check
```

---

## 🔐 Privacy

- The repository does not contain any Bot Token, real user ID, server password, or private key.
- `.env`, `servers.json`, `keys/`, `media/`, and `tmp/` are ignored by Git. Do not commit real configuration.
- Whitelist mode is enabled by default. The Bot refuses to start when allowed users are not configured.
- IPPure, bgp.tools, NodeQuality, TCPQuality, Service Unlock streaming checks, and similar features will access corresponding third-party services. Streaming uses fixed anonymous probes and at most two HTTPS country sources for auto scheduling; no account credentials or old upstream script execution. TCPQuality report-producing modes upload results to `tcpquality.ibsgss.uk` to generate a public report; route-only mode does not upload a report.
- Deleting a server only removes local Bot configuration. It does not delete or reinstall the remote machine.

## License

Original portions: MIT. Unified integration modifications: AGPL-3.0-only; the combined image is not MIT-only. See NOTICE-STREAM.md.

---

## Stream integration distribution

The public Dockerfile builds linux/amd64 and linux/arm64 independently of private
local images. Every new task resolves official latest metadata and freezes its
binary, hashes and complete source; failures never fall back to old cache.
The stable `guko-unified-v1` execution envelope is supported without interpreting
business catalogues or layouts. New jobs request whole-report IPv4 with `--family 4`;
official CLI v0.5.13 publication and dependency verification must precede GUKO
publication. Unknown execution protocols stop. Existing history is not rerun or relabelled.

`python scripts/build-source.py` creates `dist/guko-v0.7.9-source.zip` and SHA256SUMS
from tracked exact GUKO Corresponding Source (excluding unused historical CLI bundles);
per-task CLI complete source is offered independently at its frozen release.
No inventory, credentials, private fonts or recursive generated archives are
included. MIT/AGPL obligations and third-party notices remain intact.

## Kat proxy integration

SS and AnyTLS each have one entry reading all supported Kat instances through
a bounded POSIX/systemd/proc snapshot, parsed inside GUKO. The new layout is
`/etc/systemd/system/kat.service` with `/etc/kat/config.json`; inbound names map
exactly to `KatManagerTLS.<name>` / `KatManagerSNI.<name>` comments. Every SS and
AnyTLS inbound, including migrated additional names and IPv6 listeners, is exported.
Global `KatManagerAdopted` and scoped `KatManagerAdopted.<name>` validate only the
stamp format, plus an existing inbound name for scoped markers, without protocol
restrictions. Legacy per-instance units/JSON and unscoped markers remain readable.
Mixed layouts, orphan JSON in the new layout, duplicate/missing names or mismatched markers are
rejected rather than inferred. Existing nodes never
run Kat management, require remote Python or change files/services. Unknown or
conflicting authority fails closed. VLESS new actions and executors are removed;
old callbacks explicitly reject, while historical records/URI display and remote
VLESS services stay untouched. Snell is unchanged.

Only a separate, expiring, user/chat/server/protocol-bound confirmation may install
a missing managed inbound (name exactly `ss` or `anytls`, regardless of service
state). Additional names do not substitute for the managed inbound. Any legacy Kat
unit blocks installation with an instruction to run `kat manage migrate` (requires
Kat ≥0.9.0) on the machine first; GUKO never migrates. `kat manage install <kind>
--host … --name <kind> [--port …] --sha256 … --yes` appends and hot-reloads the shared
configuration, creating/starting the service only when absent. Readback requires exactly one new
inbound named exactly `ss`/`anytls`, with unchanged previous inbounds, global
configuration and existing TLS/SNI markers. Auto-named `-2`/`-3` additions are refused;
a later view recognizes the managed name and does not offer another installation.
Missing prerequisites stop; dependencies are never installed and existing shared kernels are never upgraded.

New installation needs Kat-Server ≥0.9.0 built-in management, checked through bounded,
single-line `kat manage capabilities` JSON: manage_api=1, matching layout, install
action, selected kind and every used install flag (including --name and --yes). Existing
`/usr/local/bin/kat` is used without any download or upgrade. Unsupported kernels
are refused with an explicit instruction to upgrade first (`kat manage update` or
manually to ≥0.9.0). Only a missing kernel resolves official stable latest, freezing
the binary and same-release `.sha256` and checking hashes remotely before probing
capabilities. When latest is still 0.8.4 without manage, installation safely refuses;
there is no old installer fallback or apt dependency bootstrap. JSON is parsed in
GUKO, not with remote Python/jq. Probe and install own separate self-cleaning temp
directories; installation downloads the same frozen assets again and requires the
exact approved capabilities digest, avoiding a persistent executable across SSH
sessions. Offline tests cover incompatible/malformed/oversized capabilities, old
existing kernels, SHA256 verification, Python-free scripts, confirmation and races.

Readback is file evidence,
not connectivity or effective-credential verification. Unknown TLS export is marked
unsupported, never silently insecure. Release verification uses offline regressions and isolated containers, not live
measurements, installations or Telegram messages. Publishing does not deploy.

After publication, exact Corresponding Source: https://github.com/shui1iao/GUKO/releases/download/v0.7.9/guko-v0.7.9-source.zip ; verify SHA256SUMS in the same Release. OCI revision identifies the source commit. MIT/AGPL and third-party notices remain applicable.
