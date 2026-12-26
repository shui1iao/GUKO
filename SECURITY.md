# 安全说明

GUKO 是自部署服务器管理 Bot。它会保存 SSH 凭据，并能触发预置的只读/测试类任务；当前定位不是通用远程命令执行工具。请按下面规则部署。

## 必须自建 Bot

- 不要使用别人提供的公共 Bot。
- 请在 Telegram BotFather 创建自己的 Bot，并把 token 写入 `.env` 的 `BOT_TOKEN`。
- 不要把 Bot Token 提交到 GitHub、截图或发到群聊。

## 必须白名单

- `ALLOWED_USERS` 不能为空；为空时程序会拒绝启动。
- 非白名单用户只能看到“无权限”和自己的 Telegram ID。
- 建议只允许自己的 Telegram 用户 ID。
- 不建议把 Bot 加入群聊；如果一定要加群，也不要把群成员都加入白名单。

## 管理员权限

- `ADMIN_USERS` 为空时默认等于 `ALLOWED_USERS`。
- 管理员可以添加、修改、删除和测试服务器，管理凭据，导出脱敏配置。
- 普通白名单用户不能修改服务器清单，但可以查看服务器和历史，并启动已启用的检测及代理任务，其中 Kat / Snell 可能在确认或点击后安装服务。只把可信任的人加入 `ALLOWED_USERS`。
- 不需要的功能请用 `ENABLE_*=false` 停用；停用后按钮和命令都会被拒绝。

## SSH 密钥和密码

- 推荐使用 SSH 密钥，不推荐密码。
- 通过 Telegram 发送私钥/密码会经过 Telegram 云端；如果介意，请手动把密钥放到部署目录的 `data/keys/`（旧布局为 `keys/`），然后在配置里写容器内路径 `/data/keys/...`。
- Bot 保存上传的私钥时会放到 `/data/keys/` 并设置 `0600` 权限。
- Bot 不会在回复里回显私钥或密码。

## SSH 主机指纹

- 首次连接时记录主机指纹，之后指纹改变会拒绝连接。
- 记录保存在 `TMP_DIR/ssh_known_hosts`（新布局为 `data/tmp/ssh_known_hosts`），请和其他数据一起持久化。
- 服务器重装后，请先通过其他途径核对新指纹，再用 `ssh-keygen -R '<主机>' -f <文件>` 删除旧记录；非 22 端口写成 `[主机]:端口`。

## 远程命令

- Bot 不提供执行任意命令的功能。
- 命令行工具 `guko.py run` 等价于直接 SSH 执行命令，任何能进入容器或读取部署目录的人都可以使用，请限制主机访问权限。

## 开源/备份

不要提交或公开：

- `.env`
- `data/`、`fonts/`
- `servers.json` 及其备份、`history.json`
- `keys/`、`media/`、`results/`、`tmp/`
- `docker-compose.yml` 中的真实环境变量
- 任何 Bot Token、SSH 密码、私钥、真实服务器 IP 清单

仓库只应提交：

- `.env.example`
- `servers.example.json`
- `docker-compose.example.yml`
- `docker-compose.legacy.example.yml`
