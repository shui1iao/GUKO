# GUKO

[![Release](https://img.shields.io/github/v/release/shui1iao/GUKO?style=flat-square&color=2563eb)](https://github.com/shui1iao/GUKO/releases/latest)
[![Docker Image](https://img.shields.io/badge/ghcr.io-guko-2496ED?style=flat-square&logo=docker&logoColor=white)](https://github.com/shui1iao/GUKO/pkgs/container/guko)
[![License: MIT + AGPL](https://img.shields.io/badge/License-MIT%20%2B%20AGPL-64748b?style=flat-square)](NOTICE-STREAM.md)

**中文** | [English](README.en.md)

**轻量级 VPS / 服务器管理 Telegram Bot**——集服务器状态面板、SSH 运维管理、一键质量与解锁测速、代理协议部署入口于一体。

> 私聊打开 Bot 即可查看服务器列表、实时负载与流量，在 Telegram 内完成服务器增删改、SSH 连通性测试，并一键调度 IP 质量 / NodeQuality / TCPQuality / 流媒体解锁 / NextTrace / GB5 / Kat / Snell 等任务。默认严格白名单模式，适合个人自托管。
>
> 上游任务执行器解耦架构与协议安全边界详见 [EXECUTOR.md](EXECUTOR.md)。

---

## 🎯 核心特性

- **服务器状态面板**：展示在线数量、CPU / 内存 / 硬盘、流量、实时网速、系统信息等。
- **Telegram 内添加服务器**：支持单台添加、批量导入、编辑、删除和 SSH 连通性测试。
- **灵活 SSH 鉴权**：支持默认密钥继承、每台独立密钥、已有密钥路径、上传 / 粘贴私钥、密码登录。
- **常用测试与协议入口**：支持 IP 质量、NodeQuality、TCPQuality、流媒体解锁、NextTrace、GB5、Kat SS、Kat AnyTLS、Snell 等任务。
- **IP / 域名工具**：支持 IPPure 官方图片与 bgp.tools BGP 路由图。
- **适合 Docker 部署**：提供 Docker Compose、Makefile 和初始化脚本。

---

## 🚀 快速开始

先准备：

1. 到 [@BotFather](https://t.me/BotFather) 创建 Bot，拿到 `BOT_TOKEN`。
2. 用 [@userinfobot](https://t.me/userinfobot) 或 [@RawDataBot](https://t.me/RawDataBot) 获取你的 Telegram 数字用户 ID。

提供 2 种部署方式，**推荐 Docker Compose**。

### 方式一：Docker Compose（推荐，无需 git clone）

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

`install.sh` 只创建缺少的文件和目录，不覆盖、不移动已有内容，可以重复运行。使用 SSH 密钥时，把私钥放进 `data/keys/`（默认文件名 `id_ed25519`）。

> 已经在用 GUKO？旧的目录布局可以继续使用，请直接看[升级](#升级)，不要换成这里的 Compose 文件。

`docker-compose.yml` 已显式设置 `name: guko`，因此在 Docker / DockUP 等管理面板里会显示为 `guko`，不会因为部署目录不同变成随机目录名。

最小配置里只需要先改：

```env
BOT_TOKEN=replace-me
ALLOWED_USERS=123456789
ADMIN_USERS=123456789
```

启动后在 Bot 里发送 `/addserver` 添加第一台服务器。


### 方式二：源码构建（开发用）

```bash
git clone https://github.com/shui1iao/GUKO.git
cd GUKO
make init
nano .env
make up
make logs
```

`make up` 会从当前源码构建 `guko:local` 并运行它，不会拉取或运行正式镜像。只构建镜像用 `make build`，等同于：

```bash
docker build -f telegram-bot/Dockerfile -t guko:local .
```

本地构建不需要任何额外参数，版本号取自 `version.txt`。

---

## 💬 使用方式

### 打开面板

私聊 Bot 发送：

```text
/start
```

Bot 会显示 GUKO 总览面板，可以点服务器查看详情。

### 添加服务器

点击 **➕ 添加服务器**，或者发送：

```text
/addserver
```

#### 单台添加

选择 **添加单台**，按提示发送：

```text
名称 IP [端口] [用户]
```

示例：

```text
hk-01 203.0.113.10 22 root
jp-01 203.0.113.20:2222 debian
```

省略端口或用户时继承默认设置。然后 Bot 会询问登录方式：沿用默认配置、已有密钥路径、上传 / 粘贴私钥、密码，或不测试登录。

> 选择“不测试登录”只跳过登录测试；保存后仍会通过 SSH 连接一次服务器，用来探测 IPv6。

添加后可用按钮或命令测试：

```text
/testssh hk-01
/testall
```

服务器详情页也支持 **编辑** 和 **删除**；删除需要二次确认，只会删除本地配置，不会操作远端机器。

- 已有服务器的 ID 保持不变；新增的服务器使用不会复用的新 ID，删除后重新添加也不会接上旧按钮。
- 新增时如果名称、别名、ID 或“SSH 地址 + 端口”与现有服务器冲突，会拒绝并提示，不会覆盖或合并。要修改现有服务器请用 **编辑**。
- 添加流程 10 分钟内有效，只有发起人能继续操作。

#### 批量导入

选择 **批量导入** 后，Bot 会先问：

1. 是否全部使用同一个 SSH 端口，还是每台自己写端口。
2. 是否全部使用同一把密钥、同一个密码、每台自己写认证，还是不测试登录。

整批一次提交：任何一行格式错误或与现有服务器冲突，整批都不会写入。含空格的字段请用引号括起。

统一端口时，每行不要再写端口：

```text
hk-01 203.0.113.10 root
jp-01 203.0.113.20 debian
sg-01 203.0.113.30 root
```

如果选择“每台自己写端口”：

```text
hk-01 203.0.113.10 22 root
jp-01 203.0.113.20 2222 debian
sg-01 203.0.113.30:53580 root
```

如果选择“每台自己写认证”：

```text
hk-01 203.0.113.10 22 root key:/data/keys/hk_ed25519
jp-01 203.0.113.20 2222 debian password:your-password
```

> Telegram 里发送密码 / 私钥会经过 Telegram 云端。建议使用私有 Bot，并限制 `ALLOWED_USERS`。

### 命令

- `/start`、`/help` — 打开 GUKO 面板
- `/list` — 查看服务器列表
- `/status` — 查看总览
- `/addserver` — 添加 / 批量导入服务器（管理员）
- `/testssh <名字/IP/ID/别名>` — 测试单台服务器 SSH（管理员）
- `/testall` — 批量测试 SSH（管理员）
- `/exportconfig` — 导出脱敏配置（管理员）
- `/info <名字/IP/ID/别名>` — 查看单台详情
- `/jobs` — 查看后台任务
- `/history <名字/IP/ID/别名>` — 查看测试历史
- `/ip <IPv4 或域名>` — IPPure / BGP 工具
- `/nexttrace <服务器> [目标]` — 路由追踪，默认目标 `1.1.1.1`
- `/version` — 查看版本

名称优先完整匹配；只写一部分时，必须只对应一台服务器才会生效。对应多台时按未找到处理，请改用 ID。

### 提示“按钮已失效”

按钮 24 小时后过期。Bot 重启后，或服务器的名称、地址、端口、用户改变后，旧消息里的按钮也会失效，避免操作到错误的机器。发送 `/list` 重新打开即可。

---

## ⚙️ 配置说明

完整示例见 [.env.example](.env.example)。`BOT_TOKEN` 和 `ALLOWED_USERS` 必填，其余可保持默认。

| 变量 | 是否必填 | 默认值 | 说明 |
|---|---:|---|---|
| `BOT_TOKEN` | 是 | - | Telegram Bot Token |
| `ALLOWED_USERS` | 是 | - | 允许使用 Bot 的 Telegram 数字 ID，多个用英文逗号分隔 |
| `ADMIN_USERS` | 否 | `ALLOWED_USERS` | 管理员 ID，能添加、修改、删除和测试服务器；须同时在 `ALLOWED_USERS` 中 |
| `DATA_DIR` | 否 | `/data` | 容器内数据目录 |
| `GUKO_INV` | 否 | `/data/servers.json` | 服务器清单路径 |
| `MEDIA_DIR` | 否 | `/data/media` | 图片和报告输出目录 |
| `TMP_DIR` | 否 | `/data/tmp` | 临时文件目录 |
| `KEYS_DIR` | 否 | `/data/keys` | SSH 私钥保存目录 |
| `GUKO_DEFAULT_USER` | 否 | `root` | 默认 SSH 用户 |
| `GUKO_DEFAULT_PORT` | 否 | `22` | 默认 SSH 端口 |
| `GUKO_DEFAULT_KEY` | 否 | `/data/keys/id_ed25519` | 默认 SSH 私钥路径 |
| `ENABLE_BGP` | 否 | `true` | 是否启用 BGP 图功能 |
| `ENABLE_IPPURE` | 否 | `true` | 是否启用 IPPure 图功能 |
| `ENABLE_IPQ` | 否 | `true` | 是否启用 IP 质量功能 |
| `ENABLE_NQ` | 否 | `true` | 是否启用 NodeQuality 功能 |
| `ENABLE_TCPQ` | 否 | `true` | 是否启用 TCPQuality 三网质量、回程、国际互联和测速入口 |
| `ENABLE_GB5` | 否 | `true` | 是否启用 GB5 功能 |
| `ENABLE_SS` | 否 | `true` | 是否启用 Kat SS 读取/确认安装入口 |
| `ENABLE_ANYTLS` | 否 | `true` | 是否启用 Kat AnyTLS 读取/确认安装入口 |
| `ENABLE_SNELL` | 否 | `true` | 是否启用 Snell 管理入口 |
| `ENABLE_STREAM` | 否 | `true` | 是否启用流媒体检测 |
| `ENABLE_NEXTTRACE` | 否 | `true` | 是否启用 NextTrace |
| `HISTORY_JSON` | 否 | `/data/history.json` | 测试历史文件 |
| `RESULTS_DIR` | 否 | `/data/results` | 每次任务的原始输出与图片 |
| `HISTORY_LIMIT` | 否 | `500` | 新历史记录的保留条数；升级前的记录和最近一次完整结果不受影响 |
| `GUKO_MAX_RUNNING_JOBS` | 否 | `16` | 同时运行的后台任务上限 |
| `GUKO_STORAGE_WARN_MIB` | 否 | `0` | 存储预警阈值（MiB），`0` 为关闭 |
| `GUKO_RESULT_RETENTION_DAYS` | 否 | `0` | 结果文件自动清理天数，`0` 为不清理 |
| `GUKO_BACKUP_RETENTION_DAYS` | 否 | `0` | 清单备份自动清理天数，`0` 为不清理 |
| `CHECKPLACE_TERMINAL_FONT` | 否 | `/data/fonts/xyBarNQ.ttf` | IP 质量 / NodeQuality 图片所需字体，见[字体](#字体) |
| `GUKO_IMAGE` | 否 | `ghcr.io/shui1iao/guko:latest` | Compose 使用的镜像，可固定为某个版本 |
| `GUKO_SOURCE_URL` | 否 | 镜像内置 | 部署修改版时填写对应源码地址 |
| `BGP_FETCH` | 否 | 镜像内 `/app/tools/bgp_fetch.py` | BGP 图片工具脚本路径 |
| `IPPURE_DOWNLOAD` | 否 | 镜像内 `/app/tools/download_ippure.js` | IPPure 下载脚本路径 |
| `ALLOW_INSECURE_STARTUP` | 否 | `false` | 开发 / 迁移时跳过安全启动检查 |

> `BOT_TOKEN` 和 `ALLOWED_USERS` 必须填写；不要把真实 `.env` 提交到仓库。

**功能开关**：`ENABLE_*` 设为 `false` 后，对应功能的按钮、旧按钮和命令都会被拒绝，不只是隐藏入口。已经在运行的任务不会被取消。修改 `.env` 后需要执行 `docker compose up -d` 重建容器，`restart` 不会重新读取。

**版本号**：由镜像自带的构建信息决定。旧 `.env` 中的 `GUKO_VERSION` 不会影响显示的版本，可以删除。

---

## 🛠 运维

### 目录布局

新安装使用整目录挂载：

```text
guko/
├── docker-compose.yml
├── .env
├── fonts/             # 自备字体（只读挂载）
└── data/              # 挂载到容器 /data
    ├── servers.json   # 私有服务器清单，修改前自动备份为 servers.json.bak-*
    ├── history.json   # 测试历史
    ├── results/       # 每次任务的结果
    ├── keys/          # SSH 私钥
    ├── media/         # 图片
    └── tmp/           # 临时文件与 SSH 主机指纹（ssh_known_hosts）
```

**旧布局继续支持，不需要迁移。** 如果你的 Compose 文件分别挂载 `./servers.json`、`./history.json`、`./keys`、`./media`、`./results`、`./tmp`，保持原样即可。参考文件是 [docker-compose.legacy.example.yml](docker-compose.legacy.example.yml)。

旧布局需要注意：

- 不要直接换成新的 `docker-compose.example.yml`。它读取 `./data`，看不到你现有的清单和历史。
- `history.json` 必须是文件。如果启动时提示历史存储检查失败，先看它是不是 Docker 自动创建的空目录。是的话，停止容器后修复：

  ```bash
  docker compose down
  rmdir history.json              # 只会删除空目录
  printf '[]\n' > history.json
  docker compose up -d
  ```

- 请保留 `./results` 挂载。未完成任务的登记和历史写入前的副本也存在这里（`results/.guko-jobs/`）。
- 单文件挂载时，清单备份 `servers.json.bak-*` 只存在于容器内，重建容器后会消失，请自行备份 `servers.json`。

### 常用命令

```bash
cd <安装目录>
docker compose ps
docker compose logs -f
docker compose restart
docker compose down
```

源码目录里可以用 `make up`、`make logs`、`make restart`、`make down`。Makefile 会按现有文件自动选择新旧布局；使用自己的 Compose 文件时加上 `COMPOSE_YML=docker-compose.yml`。

### 升级

升级前建议备份 `.env`、清单、历史和密钥。新旧布局的步骤相同，沿用你现在的 `docker-compose.yml`：

```bash
cd <安装目录>
docker compose pull
docker compose up -d
```

源码部署使用 `git pull && make up`。如果以前是直接用仓库里的 `docker-compose.example.yml` 启动的，更新后请改用 `docker-compose.legacy.example.yml`。

升级后旧消息里的按钮会失效，发送 `/list` 重新打开。

`latest` 只会在同一版本的镜像、源码包和 GitHub Release 全部就绪后更新。需要固定版本时，在 `.env` 中设置 `GUKO_IMAGE=ghcr.io/shui1iao/guko:vX.Y.Z`；旧 Compose 文件则直接修改 `image:`。

### 任务中断与磁盘空间

- Bot 重启时，未完成的任务会标记为中断，远端状态需要自行确认；不会自动重试。
- 历史文件损坏或无法读取时，Bot 会停止启动并保留原文件，不会用空历史覆盖。
- 默认不删除任何结果或备份。设置保留天数后，也只清理此后新产生的文件；仍被历史引用的结果和最新一份清单备份始终保留。

---

## 🧾 直接写配置文件批量添加

推荐在 `defaults.ssh` 里写公共默认值，每台服务器只覆盖不同的部分：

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

兼容旧格式，下面这种仍然可用：

```json
{
  "name": "legacy",
  "host": "203.0.113.40",
  "user": "root",
  "port": 53580,
  "key": "/data/keys/server_key"
}
```

密钥路径是容器内的路径。Bot 运行时也会写这个文件，请先停止容器再手动编辑，并保留已有的 `id` 和 `guko_id_sequence` 字段。

用命令行检查：

```bash
docker compose exec guko-bot python /app/guko.py list
docker compose exec guko-bot python /app/guko.py health
docker compose exec guko-bot python /app/guko.py run hk-01 'hostname'
```

`run` 会返回远端命令的退出码。在容器外运行 `./guko.py` 时，用 `GUKO_INV` 指定清单路径。

Bot 内还可以导出脱敏配置：

```text
/exportconfig
```

---

## 🧩 可选工具

IP质量与 NodeQuality 均默认选择「仅 IPv4」。添加服务器（含批量导入）时检测一次 IPv6 并保存地址、可用状态、原因和检测时间；菜单、切换和开始按钮只读取已存状态，不重复 SSH 探测。已记录可用时可选「IPv4 + IPv6」，已记录不可用时隐藏双栈并显示原因。实际测试在同一次 SSH 执行中更新 IP 信息；确认 IPv6 后来被禁用或已无全局地址时，清除失效地址并在结果中明确提示“没有可用 IPv6，已更新服务器 IP 状态”。即使选 IPv4，实际测试也能更新后来恢复的 IPv6；SSH／探测命令失败、超时或无效响应不会误删已知地址。IP质量双栈保留两份独立报告，含无公开链接的 IPv6 Lite；超时保留已有结果并标记未完成。

各工具说明：

| 工具 | 说明 |
|---|---|
| IP 质量 | 等上游程序真正结束，并核实收到完整报告后才算完成。双栈缺少一份时会明确提示。 |
| NodeQuality | 下载遇到临时错误会有限重试；分项脚本先校验再执行；结束后逐项核实结果，缺项或无法核实时不会显示成功。不会自动重跑或重新上传。 |
| TCPQuality | 三网质量、回程线路、国际互联、三网测速、完整检测五个入口。没有协议可选时点击后直接运行；测速和完整检测会消耗较多流量。完整检测不含教育网。 |
| 流媒体 | 使用 Service Unlock 官方最新正式版（需要 v0.5.13 或更高），整份报告固定 IPv4，自动识别出口地区。 |
| GB5 | 使用官网列出的最新 Geekbench 5。官网要求 Cloudflare 验证、无法读取列表时，直接从官方 CDN 下载最终版 5.5.1；其他错误则停止。不使用 Geekbench 6。 |
| NextTrace | 每次使用官方最新正式版，在任务临时目录运行，不安装到系统。 |
| IPPure | 确认目标正确、评分已加载且 IP 已隐藏后才发送图片。 |
| BGP 图 | 只接受完整的 IPv4 或域名；域名解析一次并使用该地址。 |
| Kat SS / AnyTLS | 默认只读查看；未安装时另行确认后才会安装，见下文。 |
| Snell | 查看配置，或在未安装时安装；安装后核实配置、端口和版本，不代表已验证可以连接。 |

检测本身完成后，图片生成、保存或发送失败会单独提示，不会把检测结果改成失败。

### Kat SS / AnyTLS

- 查看配置只读取文件和服务状态，不在远端运行 Kat，也不修改任何内容。显示的是配置文件里的节点信息，不代表已验证可以连接。
- **只读，不安装**：旧的每协议一个服务的布局、独立 Kat 实例，以及存在旧后端痕迹或归属不明的机器。旧布局请先在机器上执行 `kat manage migrate`（需要 Kat 0.9.0 或更高），GUKO 不会代为迁移。
- **新安装**需要 root、Linux amd64、systemd，以及远端已有 `bash`、`curl`、`sha256sum`、`mktemp`、`timeout`、`flock`。缺少任何一项都会停止，不会自动安装依赖，也不会升级已有内核。
- 安装确认 10 分钟内有效，只对当前用户、聊天、服务器和协议有效。服务器地址或远端配置有变化时需要重新确认。
- 安装时连接中断会显示“结果未知”，并尝试一次只读核实；不会自动重装。

### 字体

IP 质量和 NodeQuality 的图片需要自备字体 `xyBarNQ.ttf`，放进 `fonts/` 目录。镜像不包含该字体，使用前请确认已获得授权。缺少字体时检测照常进行，只是无法生成图片。流媒体、NextTrace 和 GB5 图片使用镜像自带字体。详见 [RENDERING.md](telegram-bot/RENDERING.md)。

### Nezha 同步（实验性，默认不启用）

见 [optional/README.md](optional/README.md)。它只新增和更新来自 Nezha 的条目，不会删除服务器，也不会改动手动添加的服务器和已保存的 SSH 目标。

---

## 🧩 不使用 Docker 运行（开发用）

需要 Python 3.13、`openssh-client`、`sshpass`。图片功能还需要 Node.js 24、Playwright 1.59.1、Chromium、`librsvg2-bin`，以及 DejaVu 和 Noto CJK 字体；具体以 [Dockerfile](telegram-bot/Dockerfile) 为准。程序不会自动读取 `.env`，也不会自动下载缺少的工具。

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

语法检查：

```bash
make check
```

---

## 🔐 隐私说明

- 仓库不包含任何 Bot Token、真实用户 ID、服务器密码或私钥。
- `.env`、`data/`、`fonts/` 以及旧布局的清单、历史、密钥和结果目录已加入 `.gitignore`，不要提交真实配置。
- 默认白名单模式，未配置允许用户时会拒绝启动。
- 使用 IPPure、bgp.tools、NodeQuality、TCPQuality、Service Unlock 流媒体检测等功能时，会访问对应第三方服务；流媒体通过固定匿名探针访问服务，自动选区最多查询两个固定HTTPS国家源，不提供账号凭据或执行旧上游脚本；TCPQuality 的报告模式会把检测结果上传至 `tcpquality.ibsgss.uk` 生成公开报告，纯回程识别不上传报告。
- 删除服务器只会删除 Bot 本地配置，不会删除或重装远端机器。

## License

原有部分为 MIT；统一流媒体等接入部分为 AGPL-3.0-only，因此整个镜像不是 MIT-only。详见 [NOTICE-STREAM.md](NOTICE-STREAM.md)。

**对应源码**：每个 [Release](https://github.com/shui1iao/GUKO/releases) 都附有该版本完整源码 `guko-vX.Y.Z-source.zip` 和 `SHA256SUMS`。镜像标签 `org.opencontainers.image.revision` 记录准确提交。如果你向他人提供修改版的远程服务，需要提供你实际使用的源码，并设置 `GUKO_SOURCE_URL`。

## 开发与发布

- 各工具的来源、校验和安全边界见 [EXECUTOR.md](EXECUTOR.md)。
- 多架构构建：`docker buildx build --platform linux/amd64,linux/arm64 -f telegram-bot/Dockerfile .`
- 根目录新增 Python 模块时，更新 `scripts/runtime_modules.txt` 和 Dockerfile 的 `COPY`；测试会检查两者一致。
- `python scripts/build-source.py --commit <提交>` 只从该提交的 Git 对象生成正式源码包。不带参数时生成 `-dev-source.zip`，内容来自工作目录，不能当作正式源码发布。
- 离线测试需要镜像内的依赖，先构建测试程序：

  ```bash
  CGO_ENABLED=0 go build -o tests/native-fixture tests/native_fixture.go
  python -m unittest discover -s tests -v
  ```

- 发布流程：`main` 上同一提交的 CI 通过 → 推送版本标签 → 核对版本与提交，生成并校验附件 → 构建多架构镜像 → 创建 GitHub Release → 最后更新 `latest`。已有 Release 不会被覆盖，发布也不会自动部署任何实例。
