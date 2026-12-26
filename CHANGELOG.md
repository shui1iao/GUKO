# Changelog

## [0.8.0] - 2026-12-27 — 修复误报成功，重做任务与服务器安全

本版全面检查并重构了任务、服务器清单、按钮和发布流程。重点修复：GitHub 下载出错时 NodeQuality 误报成功；旧按钮可能指向另一台服务器；历史写入失败后任务一直显示运行中。

### 升级须知

- 旧布局（分别挂载 `servers.json`、`history.json` 等）继续可用，不需要迁移，请沿用现有 Compose 文件。`docker-compose.example.yml` 现在用于新安装，改为整目录挂载 `./data`；旧布局的参考文件是 `docker-compose.legacy.example.yml`。
- 如果 `history.json` 是 Docker 误建的目录，Bot 会停止启动并提示，修复方法见 README。
- 升级后旧消息里的按钮会失效，请发送 `/list` 重新打开。
- 新安装 Kat 要求远端已有 `flock`。

### 服务器与操作安全

- 服务器 ID 保持不变，新 ID 不再复用；新增或导入遇到冲突时拒绝，不再覆盖已有服务器。批量导入整批成功或整批不写入。
- 按钮和添加流程绑定聊天、服务器及操作人；服务器变更、Bot 重启或过期后失效。
- `ENABLE_*=false` 会拒绝启动任务，不再只是隐藏按钮。
- “不测试登录”明确说明仍会通过 SSH 探测 IPv6。
- Kat 安装确认绑定实际 SSH 目标和配置快照；安装中断时显示结果未知并只读核实。旧布局和独立实例只读。Snell 新装后核实配置、端口和版本。

### 任务与结果

- 任务启动前先登记，重启后标记中断，不自动重试；历史损坏时停止启动，不再用空历史覆盖。
- 每个任务单独保存结果；自动清理默认关闭。
- 所有工具读取官方来源、目标机下载已校验的脚本时，对 GitHub 503、断连等临时错误有限重试，并说明具体原因（如 API 限额用完）；Kat 安装资产下载不自动重试。NodeQuality 另有脚本校验和分项核实，缺项不再显示成功。
- IP 质量等程序真正退出并核实完整报告；IPPure 确认 IP 已隐藏才发图。
- GB5 在存档前清除认领参数，并只清理本任务的临时 swap。
- 图片、存档或发送失败不再把已完成的检测改成失败。

### 部署与发布

- 镜像、源码包和 GitHub Release 由同一流程按同一提交生成并校验，全部成功后才更新 `latest`。
- 正式源码包只取自指定提交；从工作目录生成的包标为 `-dev`。
- 版本号取自镜像构建信息，不再受旧 `.env` 影响。
- `make up` 从源码构建并运行本地镜像；`install.sh` 会创建缺少的历史文件，不覆盖已有内容。
- CI 逐个检查 Shell 脚本，并检查镜像内模块是否齐全。
- 可选的 Nezha 同步改为只合并，不删除服务器。

## [0.7.9] - 2026-12-11 — 适配 Kat 单进程布局与内置管理

- **识别 Kat 单进程布局**：支持 Kat-Manager v0.2.0 / Kat-Server v0.9.0 的 `kat.service` + `/etc/kat/config.json` 布局，完整列出每个入站（含同协议的多个入站与 IPv6 监听）；旧的每协议一个服务布局仍可正常查看，新旧布局混存或形状不一致时拒绝操作。
- **新装改用内置 `kat manage`**：Bot 安装 Kat 节点时调用 Kat-Server ≥ 0.9.0 自带的 `kat manage`，远端服务器不再需要 python3，也不再下载独立管理脚本。已有内核直接复用、不擅自升级；内核不支持 `kat manage` 时提示先升级；无内核时下载官方正式版并双端校验 SHA256。
- **安装更安全**：保留二次确认与配置前后快照比对；新入站以协议名精确命名并只追加、热重载，其它入站和全局配置不变；旧布局下拒绝安装并提示先执行 `kat manage migrate`。
- **修复**：已接管（Adopted）标记的校验不再误拒 SS / SOCKS5 等入站；发布脚本在版本文件已就绪时不再因空提交中断。

## [0.7.8] - 2026-12-07 — 流媒体完整报告默认 IPv4

- **整份报告固定 IPv4**：新流媒体任务执行 `service-unlock --machine --family 4 --timeout 6 --workers 4`，原生、扩展检测与自动出口选区均由 CLI 使用 IPv4；不再将只约束扩展项的参数冒称为整份报告选族。
- **保持入口与执行契约**：沿用现有流媒体入口，不增加协议族或地区菜单；同次 CLI 原 JSON/ANSI/单图、安全校验、退出码、独属清理、历史及来源证据不变，其他工具保持现有行为。
- **正式依赖与分发**：需要支持 `--family` 的 Service Unlock 正式版 v0.5.13；v0.5.12 不支持该参数，不回退 `--extra-family`、旧 CLI 或旧脚本混栈。每任务仍查官方正式 latest 并冻结同发行 binary/SUMS/完整源码，CLI 正式发布及依赖核验是本版发布前置条件。
- **版本与验证同步**：统一 v0.7.8 运行版号、公开镜像和对应源码元资料、README/执行器契约、当前打包示例及离线验证参数；保留历史 CLI 资产但不将其放入公共镜像构建上下文或 GUKO 对应源码包。发布不等于部署。

## [0.7.7] - 2026-11-29 — 修复超长 BGP 图发图失败、GB5 官网 Cloudflare 验证与全站发图兜底

- **修复超长 BGP 图触发 `Photo_invalid_dimensions`**：`bgp_fetch.py` 渲染前解析 SVG `viewBox`/宽高，若按 `2400` 宽渲染会导致 `宽 + 高 > 9600` 则按比例降低矢量宽度直接出图，并在渲染后通过 Pillow 二次核验尺寸。
- **全站 Telegram 发图统一尺寸与回退保护**：`bot.py` 新增 `send_telegram_photo()` 统一替代全部 12 处裸 `send_photo`（覆盖 BGP、IPPure、IP质量、NodeQuality、TCPQuality、流媒体、NextTrace、GB5 与历史记录重发）；超 `宽 + 高 > 10000` 或 `> 10MB` 自动临时等比缩放，极端细长图（宽高比 `> 20:1`）或 Telegram 仍拒收时自动降级 `send_document` 原图发送。
- **修复 Geekbench 5 因官网 Cloudflare Challenge 失败**：`tool_sources.py` 新增 `CloudflareChallengeError`，在 `www.geekbench.com/download/legacy/` 返回 403 Cloudflare Challenge 时改从官方 CDN 实时拉取 Geekbench 5 最终版 `5.5.1` 并严格校验 SHA256（普通断网或页面仅含 GB6 仍停止，不使用 GB6 兜底）。
- **清理与元数据修复**：补齐 IPPure 任务失败/取消时的临时目录清理与 Chromium `finally` 关闭；补齐 IP质量与 NodeQuality 结束消息的 `tool_source` 传入，并将流媒体对应源码包链接改为动态跟随 `GUKO_VERSION`。

## [0.7.6] - 2026-11-24 — 修复 Docker 单文件挂载写入 EBUSY 与补齐读写锁

- **修复 Docker 单文件挂载原子写入报错**：`_atomic_write_json()` 优先保持同目录临时文件 `fsync` + `os.replace`；遇到单文件 bind mount（如 `./servers.json:/data/servers.json`、`./history.json:/data/history.json`）触发的 `EBUSY` / `EXDEV` 时，自动在进程内锁保护下回退为原地覆写、`truncate` 与 `fsync`，并始终清理临时文件，消除 `[Errno 16] Device or resource busy` 失败。
- **补齐读写互斥与读-改-写锁覆盖**：为 `load_inventory()`、`load_history()` 以及服务器清单/历史记录的读-改-写操作统一加锁，防止单文件挂载原地覆写期间并发读到半截 JSON 或并发任务相互覆盖。

## [0.7.5] - 2026-11-23 — 原子写并发锁、SSH 防注入、NodeQuality 清理与隐私脱敏

- **数据持久化安全加固**：`servers.json` 与 `history.json` 读写增加进程内并发锁及同目录原子替换写（`fsync` + `os.replace`，权限 `0600`），防止并发异步任务覆盖或写出半截 JSON。
- **SSH/SCP 参数与临时脚本清理加固**：`auth.py` 在 SSH/SCP 目标参数前补齐 `--` 分隔符并校验非法前缀防选项注入；NodeQuality 远端临时脚本 `trap` 扩展覆盖 `EXIT HUP INT TERM` 减少断连残留。
- **内置组件与隐私清理**：同步内置 `service-unlock` 至 `v0.5.11`，脱敏 `tests/test_bgp_fetch.py` 中的历史测试 IP，并新增可选环境变量 `GUKO_COMPACT_PHOTO_ONLY` 支持精简纯图推送。

## [0.7.4] - 2026-11-20 — NodeQuality 误判修复与单选项入口直跑

- 修复 NodeQuality 有完整报告却误报失败的问题：上游 `LloydAsp/NodeQuality` 在正常收尾的 `post_cleanup()` 末尾固定 `exit 1`。现仅当退出码为 `1`、已产出有效报告链接、输出已进入正常的「安装后清理 / Clean Up after Installation」阶段且无挂载/目录清理报错时判为成功，同时如实保留原始 `exit_code`；真实失败与中途中断仍保持失败。
- 单选项菜单改为点击直接运行（旧消息回调保持兼容）：
  - 🎬 流媒体检测直接运行，不再进入仅含「开始流媒体检测」的二次确认菜单。
  - Kat 代理入口（SS / AnyTLS）直接执行只读查看节点（未安装时仍保留后续明确安装确认）；Snell 保持双项菜单。
  - 📡 TCPQuality 的 🚀 三网测速与 🧪 完整检测直接运行；无 IPv6 的机器点击 📡 三网质量 / 🧭 回程线路也直接按 IPv4 运行，有 IPv6 时仍保留协议族选择。
  - 🧪 IP质量在无 IPv6 的机器上点击直接按 IPv4 运行并照常刷新 IPv6 状态，有 IPv6 时仍保留 IPv4 / IPv4 + IPv6 菜单。

## [0.7.3] - 2026-11-05 — 全项目执行器解耦

- 所有直接入口按上游执行器边界工作：每任务官方查新、冻结同次version/commit/hash/source，失败不退旧；普通release/检测项增删/地区字段/标题顺序布局/源码重构不再要求机器人静态适配。
- Stream只校验既有guko-unified-v1 --machine完整信封、退出协议和UTF8/JSON/大小/终端控制安全，原terminal安全渲染、原JSON存档；不重算Unknown/国家/主结论，不复刻检测目录、列色和source祖先。额外业务字段/未来同协议发行原样保。
- TCP/IPQ/NQ/Snell去源码token指纹；保TCP必要no-rootfs/CLI实际help、NQ自选项/IPv4IPv6和原报告、IPQ官方链接、NextTrace用户target/临时asset。可选图片/链接提取失配时保留完整原输出和历史，区分执行失败与展示失败。NQ不再sed改上游源码，当前分项可用本次stdout原报告切片；未知布局退原文而非猜测。
- Kat SS/AnyTLS不按普通core版本或manager实现token放行；保配置shape/TLS/凭据/哈希、只读已有、不能升级共享核、缺前置不补、一次确认和多次竞态guard；执行前实际CLI --help解析所需参数，复用核显式指定原binary/hash。未知真实配置/操作协议仍停止。Snell原渠道可含beta，已有只读/缺才原安装保；VLESS不复活。
- NextTrace/GB5/BGP/IPPure原已合理解耦的来源边界不乱改；GB5仍5系列，官方无法确认latest5即停止，不猜CDN/退5.5.1/迁6。NQ内部依赖和自有renderer/字体不热更新。
- 完整对应源、许可、历史和取消timeout owned清理保。准确源独立构建/回归及匿名关键消费证据随交付；mock不是现场，arm64仅QEMU构建非实机。本次仅正式公开及SG pull/新回滚准备，不改生产compose/容器/CLI/短链，主控另取当时空闲确认后单服务更新。

## [0.7.2] - 2026-11-05 — 六主项目的辅助地区恢复

- 对接CLI v0.5.8，ChatGPT/TikTok/YouTube/Spotify/Reddit/Google从官方同平台来源补辅助国家；仍每平台一项目一主结果，22+134/Regional原名及auto单地区不变。
- 辅助成功/失败不改变主status/value/error/detail/checked_at/elapsed_ms或退出，Spotify国家不等于可注册。YouTube仅自身countryCode，不Google/出口fallback。已有国家不覆盖，其它项目未知仍空。
- 六项增加有界官方辅助请求，与原core共用direct/system-selected Stack；每项目辅助budget≤--timeout，Google两步共享；可能增加总耗时，不保证同IP/固定族/登录播放。
- services三指定ID新增可选ISO2 region；严格消费者需同步。GUKO明确0.5.8 strict/raw→同次ANSI/source，历史原图JSON源offer不重测补贴地区。非stream/代理/GB5规则不改。
- 发布前通过准确源离线回归与构建，具体最终证据随发行交付；无真实业务全扫/注册登录/安装/TG测试，arm64未实机。短链与SG运营切换另由主控确认后执行，公开发布不等于已部署。

## [0.7.1] - 2026-11-05

### 真正单主探针与区域媒体恢复
- 同步CLI v0.5.7：真正删除12项重复测量，不是只隐藏或重排；原生22=access6/services12/ai4，extra134完整保留，完整raw156。破坏性删除services google/youtube/chatgpt/netflix/spotify/reddit/prime/tiktok与AI openai/anthropic/gemini/qwen_cn；保留raw字段/语义/顺序不造alias。
- ChatGPT/Claude/Gemini仅现有Web客户端，Netflix仅片库、PrimeVideo仅访问；Qwen国际与DeepSeek/Kimi/GLM准确标(API)。每普通平台一个主状态，不再并列Web/API/Geo，Region只用该探针真实国码，没有就空。Google Search captcha原反转、Spotify Legacy signup endpoint严格Unknown/限定No不变。
- 恢复Regional media — <地区英文名>；仍默认global＋实际出口对应一个地区，不是all-region。所选区域Video/Music样本按原名/Selected顺序独立显示，包括B-Global四样本及Sky/HuluJP/RakutenJP/Bilibili版权产品，不按品牌合并。非媒体地区项仍归用途，原六用途加有内容Regional最多七组；字体/三列/单框/颜色/宽度不升级。
- 旧版并未物理删除134区域目录；本版恢复丢失栏目/原名并减少核心重复请求。global28/JP54/NA65/EU58/SEA39。

### 严格契约与保留
- 新任务明确支持CLI0.5.7 raw156/single-probe-regional，同次机器JSON+ANSI仅跑一次；严格raw/selection/原名/顺序/单状态/颜色/自然换行核对，不用bot重绘结果替代原terminal。未知未来版本/坏hash/缺source拒绝，逐任务查latest/同次冻结和ownedcleanup保。
- 旧历史0.5.4/0.5.6原图/JSON/sourceoffer重发不重测、不改标签。0.7.0的Kat PF_KTHREAD/动作/hash修复、SS/AnyTLS确认安装、VLESS新入口删除、Snell原行为及TCP/NextTrace/IPQ/NQ/GB5等全部保留。
- GB5官方无法确认latest5仍停止，不退5.5.1或6。Kat输出只是磁盘配置快照，非连通性/当前生效凭据保证。
- 两仓准确源码与离线回归在公开前同步就绪；完整许可/对应源与双架构镜像发布。未做真实业务扫描/测速/安装/TG消息，arm64交编/QEMU构建不冒实机功能验收；验证详情见交付FINAL。
- **公开发布不代表SG已更新或短链已切换**：本包只准备SG准确镜像/私有回滚材料，生产仍旧local，主控另确认用户当时空闲后单服务切换；CLI短链也归主控。

## [0.7.0] - 2026-11-05

### 累计功能
- 每个新任务从官方查最新并冻结版本/commit/hash/完整资产；缓存只省下载，查询失败、缺源/坏hash或未知契约明确停止，不回退旧版。
- Service Unlock支持明确v0.5.6 raw168/六用途组/平台单行及同次JSON+ANSI契约；保独立Web/API/来源地区/颜色、自然换行、退出码和任务owned清理。未知未来格式拒绝。
- TCP同commit wrapper/core；NextTrace任务局部程序不覆盖宿主；IPQ/NQ冻结官方当前入口，NQ内部工具不扩改；BGP/IPPure和自有渲染依赖不热换。
- GB5仅5系：若官方legacy页面不能可靠确认最新5系Linux包即明确停止，不沿用5.5.1或改GB6。此限制保留。
- SS/AnyTLS各一个Kat入口，读取全部受支持实例/多inbound；目标只用已有shell/systemd/proc/coreutils，读取不执行Manager/Kat、不要求远端Python、不写配置或启停服务。
- Kat新装必须单独、限时一次性绑定确认并多重guard；缺前置停止、不自动补依赖或升级已有共享内核。冻结同commit的Manager完整组件/pins和实际复用/新Server身份。未知TLS/SNI标unsupported，不编客户端参数；完整多节点输出，保精确secret/IPv6/URI与Mihomo UDP。
- 删除VLESS全部新任务/解析/安装能力，旧callback明确拒绝；历史/被动URI显示与远端既有VLESS保留。Snell原渠道、解析、-v、安装交互和输出不变。

### 发布与验证
- 发行回归修复：Kat仅对已确认PF_KTHREAD的内核线程跳过无exe读取，未知/不可读用户进程仍拒绝；修复无效代理动作在SSH前拒绝；冻结CLI数据上传前再核SHA256，未知新CLI契约在执行前停止。
- 离线Python284项通过（运行镜像跳过2项私有字体及1项Git归档器；归档器另在Git checkout实际通过），Node ANSI23项中19通过/4项私有golden条件跳过。0.5.6真实CLI＋HTTPmock和Width40原renderer生成fixture，无网；Hytron真实只读解析SS1＋AnyTLS1，不执行Manager或改服务。未验证真实业务连通性、真实安装及arm64实机。
- 版本遵循既有进位规则，由0.6.9进为0.7.0；完整对应源及校验、MIT/AGPL/第三方许可与双架构公开镜像同一提交，main CI先通过再tag。
- 发行验证仅离线回归/受控HTTPmock/隔离容器，不进行真实业务扫描、测速跑分、代理安装或TG测试；GB5当前官方查新受限不伪装可用。具体验证与修复证据见发行交付。
- 本次公开发布不自动更新任何运营实例；SG仍保原本地kat-proxy镜像。公开修复不会偷偷部署到该实例。

## [0.6.9] - 2026-10-18

- Replace new stream jobs with one fixed Service Unlock v0.5.4 measurement and one single-frame PNG; automatically select global + actual exit region, falling back to global with a reason.
- Keep original35/extra134 catalogue, default-family policy, current Spotify conservative Unknown/scoped-proxy-No semantics; no registration attempts or font changes.
- Strictly validate JSON/ANSI identities, ordered scope, auto metadata, single-frame rows, statuses/regions/colors and complete exit1 reports. Reuse owned SSH upload/checksum/cancellation cleanup.
- Preserve old RRC+supplement two-image history; renderer/storage/delivery failures remain separate from probe results. Non-stream features, node formats and auth policies are preserved.
- Bundle fixed dual-architecture CLI assets, complete CLI Corresponding Source/vendor/licenses and AGPL integration notices; attach exact GUKO source archive to releases.

## [0.6.8] - 2026-10-11

### Changed
- SS-Rust、AnyTLS、Xray、Snell 的安装脚本短链改为 `ss/anytls/xray/snell.siaoz.si`，旧的 `*.shuijiao.de` 即将停用。

### Upgrade notes
- 无数据迁移或配置变更；更新 GUKO 镜像即可。

## [0.6.7] - 2026-10-04

### Fixed
- 恢复已安装 SS-Rust、AnyTLS 节点「查看配置」与「安装/读取」中的 Surge 节点信息：SS 重新显示地址、端口、密码、加密、Surge 与 URI，AnyTLS 另含 Mihomo，格式与原安装脚本一致。
- 仍只读取本地配置文件，不调用管理脚本查看功能、不访问外网、不修改或重启节点；Snell、VLESS 输出不变。

### Upgrade notes
- 无数据迁移或配置变更；更新 GUKO 镜像即可。

## [0.6.6] - 2026-10-03

### Fixed
- 修复 SS-Rust、AnyTLS、Snell、VLESS 全新安装成功后，结果消息在节点配置下方又附上下载进度条、加密方式菜单、`Created symlink` 和首次 SSH 连接 `Permanently added` 提示的问题；现在成功消息只显示配置。
- 安装失败时，错误信息按实际发生顺序显示在相应步骤之后，不再统一堆到末尾。
- 已有节点的只读读取与「查看配置」行为不变。

### Upgrade notes
- 无数据迁移或配置变更；更新 GUKO 镜像即可。

## [0.6.5] - 2026-10-02

### Fixed
- 修复 GUKO 所在主机有 IPv6 路由但 IPv6 出站不通时，IPPure 图一直等待 45 秒后报 `.iptable-container` 超时、任何服务器都无法出图的问题。
- IPPure 页面在展示查询结果前会先检测访问者本机 IPv6，该请求在上述环境下会一直挂起；现在直接放弃这一请求，被查询 IP 的定位与风险数据请求保持不变。

### Validation
- 新增 IPPure 请求拦截回归测试：本机 IPv6 检测被放弃，查询 IP 所需的页面与数据请求不被拦截；撤掉修复时测试失败。
- 在 IPv6 出站不通的生产主机上实测，两台服务器 IPPure 图均在 10 秒内正常导出。

### Upgrade notes
- 无数据迁移或配置变更；更新 GUKO 镜像即可。若部署将 `IPPURE_DOWNLOAD` 指向数据目录（如 `/data/tools/download_ippure.js`），需用新镜像内的 `/app/tools/download_ippure.js` 覆盖该副本，否则仍会运行旧脚本。

## [0.6.4] - 2026-09-27

### Fixed
- 修复极简系统未安装 Python3 时，SS-Rust、AnyTLS、Snell、VLESS 的「查看配置」与「安装/读取」报退出码 127 的问题；目标机仅采集有界只读快照，配置解析在 GUKO 内完成。
- 成功快照与 SSH stderr 分离，首次连接的 known-host 提示不再干扰配置读取；异常或截断快照不会泄露原始或编码后的配置内容。
- 保持已有节点只读、不重装、不更新、不启动或重启服务；配置异常仍拒绝安装，只有完全未安装时才调用原安装脚本。
- 保留 Snell 本地主版本识别与 VLESS 原有模式；纯 VLESS 不再受无关客户端摘要损坏或超限影响，TLS/Reality 仍严格检查所需摘要。

### Validation
- 新增无 Python 主机、只读副作用审计、传输边界、SSH stderr 与 VLESS 可选摘要回归测试。
- Python 全量回归 228 项（2 项跳过）；Node 回归 23 项（4 项私有图片基线跳过），无失败。实际无 Python 主机上的 SS/AnyTLS 两个入口均已验证，配置与服务进程保持不变。

### Upgrade notes
- 无需在受管服务器安装 Python，无数据迁移或凭据变更；更新 GUKO 镜像即可。

## [0.6.3] - 2026-09-18

- 流媒体检测改用 lmc999/RegionRestrictionCheck，移除 UnlockScope 安装与解析依赖，使用上游全球及所选地区检测。
- 检测图忠实渲染原始 ANSI 终端输出，保留文字、颜色、对齐和分隔线；移除白色卡片，只排除启动噪声、统计及广告。
- 补全新加坡及东南亚国家映射，正确执行全球 + 东南亚检测；修复首次 SSH 提示干扰 IPv4 能力识别。
- 脚本命令仅展示一行可复制命令，后台保留下载检查与临时文件清理。
- 保留完整原始日志，分开记录远端、渲染和发送错误；新增真实报告与渲染回归，保持 IP质量及 NodeQuality 图像不变。

## [0.6.2] - 2026-09-18

- 删除已过时的 AmazonPV 本地解析补丁、兼容分支和源码拦截，独立 IP质量与 NodeQuality 的 IP检测均直接使用上游原版。
- 修复上游更新后出现 `IPQuality Amazon parser changed`、无法生成完整报告的问题。
- 独立 IP质量下载失败时正确返回错误，并清理临时脚本；保留 IPv4/双栈选项及现有报告渲染。
- 删除旧补丁测试，新增上游原样执行、下载失败清理和两个入口无拦截的回归测试。

## [0.6.1] - 2026-09-15

- SS、AnyTLS、Snell、VLESS 安装入口统一为已装只读：不下载管理脚本、不检查更新、不重装、不启动或重启服务，保持现有凭据与 VLESS 模式。
- 仅完全没有安装痕迹时调用原安装脚本；配置缺失、损坏、不可读或缺少 Python3 时失败关闭，不自动安装依赖。
- 直接解析配置取代有副作用的 manager view；Snell 仅本地读取客户端必需的主版本，VLESS 两种入口共享任务锁。
- 新增全协议离线真实 Shell 回归矩阵，保留安装兼容逻辑和既有生产修复。

## [0.6.0] - 2026-09-15

- 修复 AnyTLS 已安装时安装入口仅 view 当前配置，不检查更新、不重装、不轮换凭据；读取失败不回退安装。
- 完整保留已发布的 SS、IPQ、NQ、IPv6 与报告渲染修复，并新增 13 项离线 AnyTLS 回归测试。
- 按现有版本进位规则，0.5.9 的下一补丁版本由 0.5.10 归一化为 0.6.0。

## [0.5.9] - 2026-09-12

### Added
- IP质量与 NodeQuality 支持「仅 IPv4」和「IPv4 + IPv6」，默认仅 IPv4；双栈选项按已保存的服务器能力显示。
- 单台添加、批量导入时检测一次 IPv6，保存实际地址、可用状态、原因及检测时间。

### Changed
- 打开菜单、切换项目和开始按钮仅读取已存状态，不反复发起 SSH 探测。
- 实际 IP质量／NodeQuality 测试在同一次 SSH 执行中更新 IPv6 信息；确认已禁用或没有全局 IPv6 地址后，清除失效地址；仅 IPv4、双栈及未取得报告的结果均明确提示没有可用 IPv6、服务器状态已更新。
- SSH／探测命令失败、超时或返回无效响应时保留已有地址，不误判没有 IPv6；按实际 SSH host/port 校验晚到结果，不覆盖已删除或改换目标的服务器。

### Fixed
- 修复 IP质量取得 IPv4 报告后提前结束、遗漏 IPv6 的问题；双栈等待检测结束，分别生成、保存并重发结果图。
- 兼容上游 IPv6 Lite 只有完整终端报告、没有公开链接的情况，不丢图、不伪造链接。
- 图片生成或发送失败不覆盖已完成的检测结果；超时保留部分报告并明确标注未完成，临时文件和子进程及时清理。

### Upgrade notes
- 保留现有报告样式、私有显示字体及 AmazonPV 解析修复；字体、真实报告和凭据不随发布分发。
- 新的 IPv6 状态字段向后兼容；已有服务器的地址记录继续保留，实际测试时更新，无需重新添加。

## [0.5.8] - 2026-09-11

### Fixed
- 修复 IP质量、硬件、网络及回程报告顶部标题区偏左：按最终画布宽度居中，保留正文、字体、色块和原始终端数据。
- 修复独立 IP质量检测进度条与顶部横线共用一行时漏掉横线、导致标题居中不生效的问题。
- 修复 AmazonPV 地区误解析 JavaScript 代码、撑宽报告并挤乱服务列的问题；独立 IP检测及 NQ 的 IP检测共用严格地区提取规则，解析失败显示未知，不推测地区。
- 增加英文 IP标题及异常标题边界兼容；缺失或不匹配的分隔线不会导致正文被误当标题移动。

### Validation
- 补充进度条/CR/ANSI 提取、地区空值及异常代码、上游脚本变更、NQ 子 Shell 调用及标题居中回归测试。
- 152 项 Python 测试、19 项 Node 测试通过（包含仅本地执行的四类私有图片基线校验）；实际 SSH 检测链路及完整图片已验收。

### Upgrade notes
- 保留 v0.5.7 的本地私有显示字体配置；不分发字体、真实报告或凭据，无数据迁移。
- AmazonPV 修复仅用于 GUKO 调用的检测。上游解析代码结构发生未知变更时明确停止，不静默执行未验证补丁。

## [0.5.7] - 2026-09-06

### Changed
- 独立 IP质量及 NQ 单项/部分结果图统一使用离线 ANSI 终端渲染，保留字体粗细、斜体、原始图形和终端比例。
- 修复彩色背景块内文字偏上；长回程图保持居中修正并完整显示内容。
- NQ 全选四项仍只发送官方总报告链接。

### Fixed
- 使用本次 NQ 原始日志，避免读取历史结果；隔离 SSH 提示信息，防止污染报告。
- 增加输入及图片尺寸限制、离线安全策略、渲染超时/取消清理；转换失败明确提示并保留报告链接。

### Upgrade notes
- 配置新增私有显示字体：将合法取得的 `xyBarNQ.ttf` 放入 Compose 目录的 `fonts/`，只读挂载至 `/data/fonts`，设置 `CHECKPLACE_TERMINAL_FONT=/data/fonts/xyBarNQ.ttf`。字体不随源码或镜像分发，请遵守其授权。详见 `telegram-bot/resources/checkplace-terminal/README.md`。
- 未配置字体时检测仍可运行并返回链接，独立 IP/NQ 分项图片转换会明确失败，不会静默回退旧 SVG 绘图。
- 无服务器资料或历史数据迁移；更新镜像和 Compose 配置即可。

## [0.5.6] - 2026-09-01

### Added
- 为服务器清单增加管理员可用的上移/下移排序页面，调整后立即保存并在 GUKO 列表中生效。

### Fixed
- 忽略过期、重复或格式错误的排序回调，避免 Telegram 因重复编辑同一页面而报错。

### Upgrade notes
- 无需迁移配置；更新 GUKO 镜像后即可使用，现有服务器资料与顺序保持不变。

## [0.5.5] - 2026-08-31

### Changed
- 同步独立 IP 查询 Bot 的 BGP 路由图请求与安全渲染逻辑；对齐 GUKO 的宿主网络、Playwright/Chromium 运行参数，并保留受管服务器中继回退。

### Upgrade notes
- 更新镜像并同步 Compose 运行参数后生效。

## [0.5.4] - 2026-08-30

### Fixed
- BGP 路径图在 bgp.tools 返回登录/反滥用 HTML 时不再误交给 SVG 转换器，避免把 XML 解析堆栈发送到 Telegram。
- Controller 出口无法取得真实 SVG 时，通过对应受管服务器解析后的密钥 SSH 配置限时获取；使用持久化 `accept-new` 主机信任、5 MiB 流式解压/响应上限，并在转换前再次校验标准 SVG 命名空间。
- BGP 并发任务使用独立临时目录；生成、持久化或发送阶段失败及任务取消后都会清理中继配置和临时文件。

### Upgrade notes
- 无配置变更；更新镜像后即可生效。

## [0.5.3] - 2026-08-27

### Changed
- Check.Place/IPQuality 报告图改用亮字深底的高对比度终端配色，提升 Telegram 预览时的文字可读性。
- 保留固定终端网格、中文字体回退和浅色高亮背景对比度修复，避免中英文混排错位。

### Upgrade notes
- 无配置变更；更新镜像后即可生效。

## [0.5.2] - 2026-08-21

### Changed
- 发布 UnlockScope v0.1.2，并固定 GUKO 使用该版本。
- 恢复国家码显示版式：运行时检测到 US/JP/HK 等国家时，在结果状态后显示对应代码。
- 保留“全球 + 北美/日本”等检测范围显示，不额外显示实际出口或来源行。

### Fixed
- 服务器配置国家不会覆盖 UnlockScope 运行时返回的国家码。
- 北美地区组 `NA` 不再显示为国家，网页中的无关 `AF` 元数据也不会污染结果。

## [0.5.1] - 2026-08-19

### Changed
- 流媒体检测固定升级到 UnlockScope v0.1.1，结果分类标题统一使用英文。
- 可用地区使用大写代码和中文括号显示，例如 `可用（JP）`。

### Fixed
- 不可用结果不再显示地区。
- 按实际可见字形边界右对齐结果状态，修复“不可用”和“未知”因字体留白不同而越过右侧对齐线的问题。

## [0.5.0] - 2026-08-16

### Changed
- 流媒体检测从 RegionRestrictionCheck 切换为固定版本的自有 UnlockScope v0.1.0，使用结构化 JSON 结果，避免依赖终端文本格式解析。
- 按服务器出口地区映射 UnlockScope 检测区域，并保留 IPv4 优先、无 IPv4 时切换 IPv6 的策略。
- Telegram 摘要与结果图片适配 UnlockScope 状态和分类；结果图移除仓库来源与工具版本标注，收紧头部信息和留白。
- 仓库、镜像及安装示例中的 GitHub 用户名统一迁移为 `shui1iao`。

### Fixed
- 流媒体检测安装过程固定版本、校验实际二进制版本并使用私有缓存目录，下载失败时回退到对应标签的安装脚本。
- 流媒体结果图片的中文分区标题改用 CJK 字体，避免显示为方框。

### Security
- 文档明确 UnlockScope 仅使用公开 HTTP 探针，不登录账号、不提交表单。

## [0.4.2] - 2026-07-29

### Fixed
- TCPQuality 报告图恢复正常发送。上游 `tcpquality.ibsgss.uk` 已改为直接提供 2 倍分辨率 PNG，GUKO 仍按旧的 SVG 流程请求并强制校验 SVG，导致近期检测只回链接、图片全部发送失败。

### Changed
- TCPQuality 报告图改为直接使用官方 PNG 原图，不再本地转换配色、裁剪顶部或重新渲染。

## [0.4.1] - 2026-07-28

### Fixed
- NodeQuality 在极简系统缺少 `curl` 时自动通过 apt、apk、dnf 或 yum 安装所需依赖。
- 修复 NodeQuality 工作目录保留补丁中的非法 `sed` 替换，并为下载失败启用立即停止。
- NodeQuality 下载增加 60 秒超时，临时脚本下载、补丁和执行路径统一使用安全引号。

## [0.4.0] - 2026-07-27

### Added
- GB5 结果图恢复独立 Benchmark Summary 卡片，以蓝色单核和绿色多核进度条直观展示本次成绩。
- 为任务历史增加异常中断归并，GUKO 重启后不再把已中断任务永久显示为运行中。

### Changed
- 流媒体检测增加确认页，避免点击入口后直接启动耗时检测。
- Pillow 与 CairoSVG 升级到无已知漏洞的版本。

### Fixed
- GB5 在低可用内存机器上会被 OOM Killer 终止的问题；现在会按可用内存与空闲 Swap 自动创建临时 Swap 并在结束后清理。
- GB5 结果缺少分数、误带 claim 链接的问题；改为从官方 CSV 恢复单核/多核成绩，并彻底移除 claim 参数。
- Check.Place 网络质量图的 Braille 延迟图形显示为方框，以及回程路由高亮背景缺色、浅色背景文字看不清的问题。
- 配置导出未脱敏旧版默认密码字段、VLESS/Snell 历史名称缺失、协议管理临时脚本残留的问题。
- 超长域名导致 Telegram 按钮数据超过平台限制，以及 BGP/IPPure 临时图片目录未清理的问题。

## [0.3.0] - 2026-07-27

### Added
- TCPQuality 新增三网测速独立入口，不必再为测速运行完整测试。

### Changed
- TCPQuality 首页改为紧凑任务面板，三网质量和回程线路保留 IPv4 / IPv6 二级选择，国际互联直接启动。
- 三网测速和完整检测增加流量提示及二次确认，避免误触后直接消耗大量流量。
- 移除教育网独立入口，完整检测也不再运行 CERNET / CERNET2。
- 同步并固定到上游最新脚本版本，下载入口与核心脚本后分别校验 SHA256；修复旧版 `getNodes` 获取不稳定导致任务直接失败的问题。
- GUKO 继续使用上游宿主模式，避免每次任务额外创建完整 rootfs，同时把入口和核心脚本锁定在同一不可变提交。
- Docker Compose 默认启用轻量 init 进程，回收 Playwright / Chromium 遗留子进程。

## [0.2.1] - 2026-07-21

### Added
- TCPQuality 菜单改为“全国三网全测 / 仅国际互联 / 仅识别三网回程”三级入口，再按上游能力选择 IPv4 或 IPv6。
- 全国三网全测和回程识别支持 IPv4、IPv6；国际互联按上游能力仅提供 IPv4。
- 回程识别无需公开报告链接，直接返回去除 ANSI 控制符后的文本结果，并支持从历史记录重新发送。
- 新增“完整检测（含测速）”，一次运行三网、IPv4/IPv6、教育网、国际互联和 Speedtest。

### Changed
- TCPQuality 报告图改为白底高对比度配色和 2 倍分辨率，适当加宽字符间距，移除顶部两行推广文案并收紧留白。
- 补充国际互联报告分区、无报告回程任务、协议族校验、报告图转换及菜单矩阵的自动化测试。

## [0.2.0] - 2026-07-20

### Added
- 新增 TCPQuality：支持在目标服务器运行 IPv4、IPv6 或完整检测，自动返回报告链接，并把可用报告分区转换为 Telegram 图片。
- TCPQuality 结果纳入任务状态与历史记录，可重新发送最近一次报告和图片。
- 新增 TCPQuality 与版本进位自动化测试。

### Changed
- 版本号各段按十进制进位，末位达到 10 时进到中间位，中间位达到 10 时进到主版本位。
- 当前版本从旧的 `0.1.24` 系列进位为 `0.2.0`。

## [0.1.24] - 2026-06-21

### Added
- 服务器详情页在 IP/SSH 信息下方显示 CPU 核心数、内存和硬盘容量。
- 首次读取服务器配置后缓存到本地清单，后续打开详情直接使用缓存。

### Changed
- 内存和硬盘容量统一保留两位小数，小于 1GB 时显示为 MB。

## [0.1.23] - 2026-06-16

- 修复 IPPure 图片生成在 Playwright 浏览器缓存缺失时失败的问题，改为随镜像安装系统 Chromium 并优先使用可用浏览器。
- 加强 IPPure 工具环境检查，避免只检测到 Playwright npm 包但缺少浏览器二进制时误判为可用。

## [0.1.22] - 2026-06-15

- 地区识别可选对接 Kulin/Komari 面板 GeoIP 结果，减少与面板显示不一致。
- 优化地区识别公开 API 回退顺序。
- 修复 VLESS 安装自动输入的换行处理。

## [0.1.21] - 2026-06-15

- 更新地区识别数据库来源，优先使用更新的 IP 地理位置数据。
- Docker 发布镜像补充版本标签，并确保版本 tag 与 latest 指向同一发布镜像。

## [0.1.20] - 2026-06-05

- 将 TW 地区节点的默认旗帜显示为 🇨🇳。
- 地区识别优先对齐 Kulin/Nezha 使用的 GeoIP 结果。

## [0.1.19] - 2026-06-04

- 节点配置里的 VLESS/SS/AnyTLS 等节点链接改为可复制的代码块格式。
- 恢复测试结果报告链接为普通链接展示。

## [0.1.18] - 2026-06-04

- 优化测试结果里的报告链接展示，改为可直接复制的代码块格式。

## [0.1.17] - 2026-06-04

- 修复 VLESS 安装/查看逻辑：已有 VLESS 配置时识别任意 inbound，不再只检查第一个 inbound。
- 避免在目标机已有非 VLESS 的 Xray 配置时被 GUKO VLESS 安装覆盖，改为提示冲突并退出。
- 修复 Xray-VLESS-Manager 在缺少 `geoip.dat` 的机器上因 `geoip:private` 导致启动失败的问题。

## [0.1.16] - 2026-06-04

- NodeQuality 完成消息不再输出调试用的“原始报告接口”。
- 保持 NodeQuality 选择页默认空选，由用户自行选择项目或点击全选。

## [0.1.15] - 2026-06-04

- 修复 VLESS 半安装状态误判。
- 优化 VLESS 默认端口冲突处理。

## [0.1.14] - 2026-06-03

- 优化节点结果输出格式。
- 修复 VLESS 重复安装问题。

## [0.1.13] - 2026-06-02

- 修复 NodeQuality 结果链接可能被 curl 进度数字污染，确保只保留有效 32 位 token。
- 完整 NodeQuality / 全选任务只发送总结果链接，不再发送分项图片；单选或部分选择仍会发送对应分项图片。
- 修复 NodeQuality 历史记录丢失关键链接的问题，优先保留总结果、Report.Check.Place 分项报告和 Geekbench 链接。
- 修复 NetQuality 在部分机器的 TCP 大包延迟阶段卡住导致空结果的问题，为探测步骤加入超时保护。
- 保留官方 NodeQuality 生成的结果链接，不再二次上传空包或坏包生成无效链接。

## [0.1.12] - 2026-06-02

- 新增 VLESS 与 Snell 管理入口；VLESS 安装可选择纯 VLESS 或 Vision + Reality。

## [0.1.11] - 2026-06-02

- 回退 Check.Place 报告渲染为原 Python/Pillow 终端网格方案，移除实验性的浏览器截图渲染。

## [0.1.10] - 2026-06-01

- 移除任务队列模式，点击测试后直接启动后台任务；同一服务器同类任务运行中时直接提示。

## [0.1.9] - 2026-05-28

- 新增 SS-Rust 与 AnyTLS 管理入口，支持安装/更新检测与查看配置。

## [0.1.8] - 2026-05-22

- 移除老用户 Compose project 改名迁移脚本，避免把一次性改名流程误认为日常升级步骤。
- 保留新版 Compose 的 `name: guko`，新部署会直接显示为 `guko`；老部署正常更新镜像不受影响。

## [0.1.7] - 2026-05-22

- 增加老用户 Compose project name 迁移脚本，稳定处理从目录名 project 迁移到 `guko` 的容器名冲突。
- README 增加老部署升级说明，明确保留宿主机挂载数据。

## [0.1.6] - 2026-05-22

- Docker Compose 示例显式设置项目名为 `guko`，避免部署目录名影响管理面板显示。
- 更新 README 部署说明，说明 Compose project name 会固定显示为 `guko`。

## [0.1.5] - 2026-05-20

- 修正文档中的安全表述，补充 Issue 模板，并完善 Release 附件。

## [0.1.4] - 2026-05-20

- 加入基础 CI、防泄密检查、Actions Node24 兼容设置和本地项目健康检查。

## [0.1.3] - 2026-05-20

- 补齐中英双语 README、统一部署说明，并加入本地 release helper。

All notable changes to this project are documented here.

## [0.1.2] - 2026-05-19

- 修复 Release workflow YAML，确保 tag 发布会自动用 CHANGELOG 生成 Release notes。

## [0.1.1] - 2026-05-19

- 维护版本发布流程：新增 CHANGELOG 与 Release Drafter；Docker 发布保留 latest、版本号和 sha 标签。
