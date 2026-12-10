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
# 可选：对接 Kulin/Komari 后，地区识别优先使用面板 GeoIP 结果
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

然后 Bot 会询问登录方式，支持密钥路径、上传 / 粘贴私钥、密码或先保存后测试。

添加后可用按钮或命令测试：

```text
/testssh hk-01
/testall
```

服务器详情页也支持 **编辑** 和 **删除**；删除需要二次确认，只会删除本地配置，不会操作远端机器。

#### 批量导入

选择 **批量导入** 后，Bot 会先问：

1. 是否全部使用同一个 SSH 端口，还是每台自己写端口。
2. 是否全部使用同一把密钥、同一个密码、每台自己写认证，还是先只导入不测试。

常用批量格式：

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

- `/start` — 打开 GUKO 面板
- `/list` — 查看服务器列表
- `/status` — 查看总览状态
- `/addserver` — 添加 / 批量导入服务器
- `/testssh <名字/IP/ID/别名>` — 测试单台服务器 SSH
- `/testall` — 批量测试 SSH
- `/exportconfig` — 导出脱敏配置
- `/info <名字/IP/ID/别名>` — 查看单台详情
- `/health` — 只读巡检
- `/jobs` — 查看后台任务
- `/ip <IPv4 或域名>` — IPPure / BGP 工具
- `/nexttrace <服务器> <目标>` — 路由追踪

---

## ⚙️ 配置说明

`.env` 示例：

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

| 变量 | 是否必填 | 默认值 | 说明 |
|---|---:|---|---|
| `BOT_TOKEN` | 是 | - | Telegram Bot Token |
| `ALLOWED_USERS` | 是 | - | 允许使用 Bot 的 Telegram 数字 ID，多个用英文逗号分隔 |
| `ADMIN_USERS` | 否 | `ALLOWED_USERS` | 管理员 ID，能添加 / 删除服务器、执行高危功能 |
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
| `BGP_FETCH` | 否 | `/data/tools/bgp_fetch.py` | BGP 图片工具脚本路径 |
| `IPPURE_DOWNLOAD` | 否 | `/data/tools/download_ippure.js` | IPPure 下载脚本路径 |
| `ALLOW_INSECURE_STARTUP` | 否 | `false` | 开发 / 迁移时跳过安全启动检查 |

> `BOT_TOKEN` 和 `ALLOWED_USERS` 必须填写；不要把真实 `.env` 提交到仓库。

---

## 🛠 运维

所有持久化数据在安装目录下：

```text
GUKO/
├── docker-compose.example.yml
├── .env
├── servers.json       # 私有服务器清单
├── keys/              # SSH 私钥
├── media/             # 报告图片 / 输出文件
└── tmp/               # 临时文件
```

常用命令：

```bash
cd <安装目录>
docker compose ps
docker compose logs -f
docker compose restart
docker compose down
```

升级：

```bash
cd <安装目录>
git pull
docker compose pull
docker compose up -d
```

也可以使用 Makefile：

```bash
make up
make logs
make restart
make down
```

---

## 🧾 直接写配置文件批量添加

推荐在 `defaults.ssh` 里写公共默认值，每台服务器只覆盖不同的部分：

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

批量添加后可以测试：

```bash
./guko.py list
./guko.py run hk-01 'hostname'
```

Bot 内还可以导出脱敏配置：

```text
/exportconfig
```

---

## 🧩 可选工具

IP质量与 NodeQuality 均默认选择「仅 IPv4」。添加服务器（含批量导入）时检测一次 IPv6 并保存地址、可用状态、原因和检测时间；菜单、切换和开始按钮只读取已存状态，不重复 SSH 探测。已记录可用时可选「IPv4 + IPv6」，已记录不可用时隐藏双栈并显示原因。实际测试在同一次 SSH 执行中更新 IP 信息；确认 IPv6 后来被禁用或已无全局地址时，清除失效地址并在结果中明确提示“没有可用 IPv6，已更新服务器 IP 状态”。即使选 IPv4，实际测试也能更新后来恢复的 IPv6；SSH／探测命令失败、超时或无效响应不会误删已知地址。IP质量双栈保留两份独立报告，含无公开链接的 IPv6 Lite；超时保留已有结果并标记未完成。

GUKO 支持按需启用 IP 质量、NodeQuality、TCPQuality、流媒体、NextTrace、GB5、BGP 图、IPPure 图、Kat SS、Kat AnyTLS、Snell 等功能。流媒体入口逐次解析官方正式latest、冻结同发行binary/SUMS/完整源码的Service Unlock独立程序，经现有SSH传输并SHA256校验后只运行一次，默认实际出口自动选择global＋对应当地组，失败只跑global并说明原因。完整JSON与单框PNG来自同一次测量，不跑旧RRC/补充双图、不安装远端runtime；整份报告通过 `--family 4` 固定 IPv4（包括原生、扩展检测和自动出口选区），需要支持该参数的 CLI 正式版 v0.5.13；v0.5.12 不支持，不回退 `--extra-family`。完整exit1是含Unknown的有效报告，渲染/归档/发送失败不覆盖服务判据，旧双图历史保留。TCPQuality 按实际用途提供“三网质量 / 回程线路 / 国际互联 / 三网测速 / 完整检测”五个入口：三网质量和回程线路可按服务器配置选择 IPv4 或 IPv6；国际互联按上游能力使用 IPv4；三网测速和完整检测会先显示流量提示并要求确认，避免误触。完整检测运行三网 IPv4 / IPv6、国际互联和三网测速，不包含教育网检测。带报告的结果会上传至 `tcpquality.ibsgss.uk`，回程线路则直接返回文本结果。相关按钮可以通过环境变量关闭。

---

---

## 🧩 源码运行（开发用）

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

语法检查：

```bash
make check
```

---

## 🔐 隐私说明

- 仓库不包含任何 Bot Token、真实用户 ID、服务器密码或私钥。
- `.env`、`servers.json`、`keys/`、`media/`、`tmp/` 已加入 `.gitignore`，不要提交真实配置。
- 默认白名单模式，未配置允许用户时会拒绝启动。
- 使用 IPPure、bgp.tools、NodeQuality、TCPQuality、Service Unlock 流媒体检测等功能时，会访问对应第三方服务；流媒体通过固定匿名探针访问服务，自动选区最多查询两个固定HTTPS国家源，不提供账号凭据或执行旧上游脚本；TCPQuality 的报告模式会把检测结果上传至 `tcpquality.ibsgss.uk` 生成公开报告，纯回程识别不上传报告。
- 删除服务器只会删除 Bot 本地配置，不会删除或重装远端机器。

## License

原有部分MIT；统一流媒体接入修改AGPL-3.0-only，组合发行不是MIT-only。详见NOTICE-STREAM.md。

## 统一检测构建、来源与许可

- 新流媒体任务固定执行 `--machine --family 4 --timeout 6 --workers 4`，原生与扩展检测、出口国家识别均使用 IPv4；默认不传 `--region`，由 CLI 自动识别实际出口。沿用现有直接运行入口，不增加协议族/地区菜单、清单投票或额外信息报告。
- 自动读取目标机器uname，逐任务解析官方最新发行的对应架构CLI；以现有SSH认证同通道上传并SHA256核验，只执行一次完整`--machine`。不在远端装Go/Node/Python或下载执行脚本。超时/取消只清理该次独属PID/可执行文件/目录。
- 一次报告的JSON、ANSI、PNG独立存档；完整exit1/Unknown仍交付报告。渲染/存储/TG异常独立记录，必要时用同份报告完整分段文本，不改服务判据。新任务单图，历史旧两图仍能重发。
- 公开多架构构建：`docker buildx build --platform linux/amd64,linux/arm64 -f telegram-bot/Dockerfile .`。依赖版本沿v0.6.8（Python3.13、Node24、playwright1.59.1及原requirements），未升级字体/浏览器或改变网络/卷配置。`.github/workflows/docker-publish.yml`保留原精确mainCI门槛。
- 本版发布前须先完成支持 `--family` 的 Service Unlock v0.5.13 正式发行及依赖核验；v0.5.12 不支持该参数，失败不回退 `--extra-family` 或旧 CLI/脚本混栈。
- CLI不再用镜像固定版本；每任务查`shui1iao/service-unlock`官方正式latest并冻结tag/commit/arch与同发行asset集合。binary/SHA256SUMS/完整source+vendor ZIP须都匹配发行digest；缓存按摘要复用且重新核hash，每任务仍查新，失败不退旧。实际版本与immutable source offer写入任务/history的`tool_source`；旧历史不重跑、不补新版本标签。
- 原GUKO MIT通知保留；统一接入修改为AGPL-3.0-only，组合image**不是MIT-only**。见`NOTICE-STREAM.md`、`LICENSES/AGPL-3.0.txt`。提供远程交互的部署须保留准确修改版本的对应源码提供义务。
- `python scripts/build-source.py`从准确tracked通用源码生成`dist/guko-v0.7.9-source.zip`和SHA256SUMS，含真实集成/构建/许可/测试源码，不含运行数据或递归生成归档。动态CLI完整对应源按本次真实发行单独提供，不复用旧嵌入ZIP。
- 离线回归：python -m unittest discover -s tests -v（使用镜像依赖；先构建tests/native_fixture.go到tests/native-fixture）。fixture为明确CLI版本的离线HTTPmock输出，不代表真实节点解锁。

## 本地最新工具策略（2026-11-05）

- Service Unlock：只校验guko-unified-v1执行信封与传输安全，原terminal/JSON安全交付；不按普通版本/检测目录/国家/状态/颜色/布局重建或卡住。检测目录、单主结果/Regional/辅助国家由上游维护，未来同协议业务变化无需改机器人；本版新任务依赖支持整份报告 `--family 4` 的 CLI 正式版 v0.5.13。
- TCP：每任务官方正式latest解析到commit，同commit下载wrapper/core并设RAW_BASE；保--no-rootfs/现有模式。上游无签名/hash时只称官方HTTPS固定commit+内容身份，不冒称独立签名真实性。
- NextTrace：每任务官方正式latest，按支持架构选发行资产，任务临时程序+PTY；不复用PATH旧版，不写/usr/local/bin。
- IPQ/NQ：每次读取当前官方入口并确认其真实仓库/commit同内容，随后只执行该commit/hash。真实来源是xykt/IPQuality及LloydAsp/NodeQuality；NQ内部BenchOS/NextTrace/GB5等跟上游，不修改。
- GB5：仅官方legacy页面明确列出的5系列Linux包；页面403/无可确认链接则明确停止，不复用5.5.1、不迁6、不扫描猜测CDN版本。原GB5名称、评分/CSV/临时低内存swap产品保持。
- Kat SS/AnyTLS：每协议一个入口，读取全部受支持Kat实例；只读完整确认所选协议未安装后另给限时、用户/chat/服务器/协议绑定的一次性安装确认。旧ensure/install按钮不构成确认。新装调用Kat-Server ≥0.9.0内置 `kat manage`，按实际capabilities而非版本门禁校验；已有共享内核只复用，无内核才冻结Kat-Server正式latest binary及同源.sha256。远端不需要Python3；缺root/Linux amd64/systemd/下载工具即停止，不自动装依赖或升级已有内核。Snell维持原独立Manager渠道与行为。VLESS新任务/底层能力删除，旧回调明确失效，历史与远端既有VLESS原样保。
- BGP/IPPure/renderer及系统依赖随GUKO维护，不热替换、不自动升级节点。无后台更新器。
- 当前官方元数据/内容不可得、坏hash、缺必要资产/CLI对应源码或不兼容都停止。历史重发只用原报告/图片及原来源证据；没有证据的旧历史不伪造最新版。
- 正式完整对应源为同一Release的guko-v0.7.9-source.zip及SHA256SUMS；不以旧公共tag或local归档冒充。许可见NOTICE-STREAM.md。
- 公共镜像使用telegram-bot/Dockerfile独立构建，私有Dockerfile.local仅保历史运营配方；公开发布不自动部署任何实例。
- 离线fixture使用明确标注的CLI/HTTPmock来源，不代表真实服务器解锁结论；发行验证运行范围与结果见发布交付，不以构建冒充业务验收。

## Kat代理契约（v0.7.9，2026-12-10）

SS/AnyTLS读取仅用目标已有POSIX shell、systemctl/proc/coreutils作有界快照，GUKO侧解析；不运行远端Kat/Manager view/status/check，不需要远端Python，不访问节点API，不写配置或启停服务。识别新布局 `/etc/systemd/system/kat.service` + `/etc/kat/config.json`，以及旧布局kat-*实例和实际Kat进程锚定的自定义unit；多JSON/多inbound逐项保留。新布局按唯一入站name对应 `KatManagerTLS.<name>` / `KatManagerSNI.<name>`，包括迁移后的附加入站；全局 `KatManagerAdopted` 与 `KatManagerAdopted.<name>` 只核时间戳格式，后者须对应真实入站，不受协议限制。新旧布局混存、孤立JSON、缺失/重复name或标记错配一律拒绝；有限发现不完整、未知wrapper/drop-in/相对路径/替换exe、残缺或旧后端冲突一律停止，不当作未安装。完全任意名字且停止、无运行进程锚定的自定义unit，不能据本功能宣称全机不存在；若留下相关Kat配置痕迹则拒绝安装。

SS2022读取ss.key、2017读取ss.password；SS/AnyTLS每inbound单身份，非空users拒绝。AnyTLS省略tls用已知随机内存证书语义；明确匹配legacy-insecure的单cert/key仅核文件元信息、不读私钥。其它显式TLS/ACME或绑定可达性不明时标unsupported，不编SNI/指纹、不降级为insecure、不宣称完整成功。客户端输出保精确secret及IPv6/Surge转义；AnyTLS URI编码/，Mihomo带udp:true；多节点消息完整分页，不用旧三段/3600字符截断。

输出仅称“Kat实例配置文件中的节点信息，未验证连接/当前生效凭据”；磁盘文件不冒充已reload的内存配置。inactive/failed仍是已安装，不自动启动。Kat有效且旧SSRust/AnyTLSGo inactive/disabled遗留时只读Kat；旧backend活跃、仅旧痕迹或归属不明则拒绝，不回退旧配置。

新布局以name恰好为ss/anytls判断受管入站是否已安装（inactive/failed也算）；附加入站照常导出，但不替代受管入站。存在任何旧布局Kat单元时不发起安装，提示先在机器上执行 `kat manage migrate`（需要 Kat ≥0.9.0），GUKO不执行迁移。

确认安装后再次完整发现，下载前还核身份/hash；只调用内核内置 `kat manage install <kind> --host … --name <kind> [--port …] --sha256 … --yes`。新布局仅追加缺失受管入站并热重载；无kat.service时才创建服务并启动。安装输出不回传凭据日志；结束后重新只读采集真实unit/config/内核身份，确认唯一新入站的name恰好是所选ss/anytls（不接受自动命名的-2/-3），再次查看即识别为已安装，不再提供安装，原有全部入站、顶层全局配置和已有TLS/SNI标记未改变；不能仅靠成功文字报成功，失败不自动重试、升级或接管自定义第二实例。

新装依赖 Kat-Server ≥0.9.0 的内置管理功能，但不以版本号放行：执行 `kat manage capabilities`，严格校验有界单行JSON、manage_api=1、布局、install动作、所选协议及实际使用的install_flags（包括--name和--yes）。已有 `/usr/local/bin/kat` 时完全不下载、不升级；不支持时提示「该机 Kat 内核不支持内置管理，请先升级内核（kat manage update 或手动升级到 ≥0.9.0）」。无内核才解析官方正式latest，冻结同发行binary/.sha256并在远端校验后探测能力；latest仍为不含manage的0.8.4时安全拒绝，不退旧安装渠道、不apt安装依赖。capabilities由GUKO本地解析，远端不需要Python/jq。探测和安装各使用自动清理的临时目录；新内核安装阶段会再次下载同一冻结资产并校验相同capabilities字节摘要，避免跨SSH保留可执行文件。`tests/test_kat_*.py` / `tests/test_tool_sources.py` 覆盖能力缺失/坏JSON/超限、已有旧内核拒绝、同源SHA256、脚本无Python依赖、确认及竞态保护。

本次本地验证仅离线回归（已有镜像隔离运行）；不构建/发布镜像，不运行真实流媒体扫描/测速跑分/代理安装或TG测试。公开发布不自动切换运营实例。

## v0.7.9 正式对应源

正式发行后，完整源和SHA256SUMS：https://github.com/shui1iao/GUKO/releases/tag/v0.7.9 。公共镜像为ghcr.io/shui1iao/guko:v0.7.9（amd64/arm64）；org.opencontainers.image.revision标准确提交。源附件guko-v0.7.9-source.zip为本镜像对应源，非旧tag或私有local归档。动态工具的同次发行完整源仍单独随tool_source提供。MIT/AGPL及第三方义务见NOTICE-STREAM.md。
