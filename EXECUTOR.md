# GUKO — 全入口执行器契约表

除Kat已有内核只复用不查新外，每次需要下载的新任务官方查新（metadata nonce/no-cache）、同次freeze版本/commit/asset/hash/source身份；缓存只省下载、不省查新，失败不偷偷退旧。没有任意未来协议猜测或provider框架。普通业务目录、地区字段、标题顺序/报告布局和源码重构不再需要静态放行；下表只有真正执行/传输/安全边界。HTTPS固定commit内容hash是内容身份，不冒独立签名。公开发布不自动部署任何实例。

| 入口/实际run | 官方来源与冻结 | 旧耦合 → 本次改法 | 仅保必要接口/安全/报告 | 证据（离线） |
|---|---|---|---|---|
| Stream / run_stream_task | shui1iao/service-unlock正式latest；uname架构、同发行binary/SUMS/完整vendor许可source ZIP及asset SHA256 | 去精确0.5.8、原生/extra目录、country/分组、source祖先、字段/状态/Unknown/颜色/布局复刻；删除stream_terminal/stream_platforms/unified_catalogue与旧RRC死helper | `--machine --family 4 --timeout 6 --workers 4`（默认整份 IPv4；需要 CLI 正式版 v0.5.13 或更高，v0.5.12 不支持 `--family`，不退回 `--extra-family`）；guko-unified-v1最小完整envelope/report对象/原terminal；退出0/完整1；JSON重复/nonfinite/UTF8/大小/危险控制拒。原JSON+terminal/PNG，渲染失败同次原文，历史/sourceoffer保；仅owned PID/exe/目录清理 | test_stream_unified全部0.5.8真实CLI HTTPmock fixture、未来增删字段/国家/布局、历史双图与0.5.4/6/7；test_executor_decouple未来v99；test_unified_cleanup实际native子进程 |
| TCP / run_tcpquality_task | ibsgss/TcpQuality正式latest→同commit runTcpQuality.sh/core.sh，各hash与RAW_BASE | 去源码TCPQUALITY/函数内容token指纹；保持实际no-rootfs能力检测，不猜普通revision | 官方wrapper `--rootfs-help`实际usage须支持--no-rootfs；core请求模式参数`--help`真实解析后才执行；原IPv4/6/intl/route/all选项保。官方tcpquality.ibsgss.uk URL/原PNG安全；图片获取失败只记交付问题；需要报告的模式没有官方报告链接时判为无法核实，不算成功。超时/断连不算成功 | test_tcpquality既有模式/PNG/失败/历史；test_executor_decouple本地generated-shell sentinel，普通源码重构通过、缺no-rootfs或参数拒时不运行 |
| IPQ / run_ip_quality_task | https://IP.Check.Place → xykt/IPQuality/ip.sh当前入口，固定commit/hash并核入口同内容 | 去Report.Check.Place源码token门禁；旧标题/footer/边界只是可选图片提取 | 官方`-y [-4]`；IPv4/双栈都等进程真实退出，不因中途出现链接提前结束。退出0或1，且核实到所需份数的完整报告（单栈1份、双栈2份；确认无IPv6时1份，Lite可无URL）才算完成。官方Report.Check.Place链接路径/原ANSI保持；识别不到完整报告时判为未完成并保留原输出；PNG/存档/发送失败独立记录 | test_ipquality_upstream、test_ipq_protocol_selection、test_ansi_integration、test_executor_decouple新标题完整长输出 |
| NQ / run_nq_task | https://run.NodeQuality.com → LloydAsp/NodeQuality/NodeQuality.sh当前入口同commit/hash | 不改写官方主脚本。入口、版本和主脚本下载对临时错误有限重试；swap/header及所选Check.Place分项脚本先预取，核对HTTPS、大小、脚本外形和Bash语法后才执行 | 保自选4分项、答题stdin、-4/双栈及官方-d任务目录；上传前逐项核对本次所选分项的日志与JSON；缺项、回执缺失或冲突、脚本异常都不判成功，保留部分结果并列出缺项。官方清理固定exit1仅在分项核实后兼容。不自动重跑或重新上传。当前分项原日志/tee stdout仍原ANSI PNG，未来布局不识别保完整原输出/历史；不改NQ内置依赖 | test_nq_protocol_selection、test_ansi_integration真实无网shell/分项PNG/cleanup；test_executor_decouple重排原stdout及未来原文/exit2失败 |
| NextTrace / run_nexttrace_task | nxtrace/NTrace-core正式latest，对应arch Release asset/digest | 原已解耦，**无需改查新/版本规则**；仅新增原输出存档及完成后发送错误独立 | 用户target逐参数quote，任务临时binary/PTY与hash，不全局安装/不沿PATH旧版；长行换行、长报告分图，超出上限时保留完整原文；部分失败提示及文本回退保 | test_tool_sources支持架构/hash、test_full_features/renderer及既有NextTrace任务套 |
| GB5 / run_gb5_task | www.geekbench.com/download/legacy/明确列出的最新5系列Linux包→官方cdn.geekbench.com链接/hash | 读取官方legacy页面选最新5系。仅当该页面返回Cloudflare验证时，直接使用官方CDN的5系最终版5.5.1。控制端流式计算SHA256，目标机再次核对；同时最多解析/下载2个 | 仍5系/x86_64/--upload，除上述Cloudflare例外，官方无法确认latest5就停，不猜其他CDN版本、不迁6。claim/key参数在存档和发送前清除；系统OOM计数增加只作提示，不断言进程被终止。临时swap只处理本任务创建的；无法停用时保留文件并提示路径；原官方结果URL/输出，图失败独立 | test_gb5、test_tool_sources官方失败/只列6不探包；test_executor_decouple及原评分/清理套 |
| Kat SS / run_kat_task('ss') | 已有节点仅shell/systemd/proc只读，不查latest/运行管理命令；确认新装时已有核不下载不升级，无核才Kat-Server正式latest binary/.sha256 | Kat-Server ≥0.9.0内置kat manage，按真实capabilities而非版本或源码token放行；单kat.service/config.json按name和TLS/SNI标记读取，旧布局与独立Kat实例只读，不提供安装；混存/形状不一致拒绝 | 单协议一次用户/chat/服务器确认，绑定首次展示的SSH主机/端口/用户与配置快照，变化即失效；缺root/Linux amd64/systemd/下载工具/`flock`即停止不补，不需远端Python；远端以flock串行安装，占用时停止；多次snapshot/config hash race guard。单行有界JSON须manage_api=1/布局/install动作/kind及所用install_flags（包括--name/--yes）；无manage（含latest0.8.4）拒绝。探测/安装独立临时目录，重下载同冻结资产并复核相同能力摘要；内置 `manage install <kind> --host --name <kind> [--port] --sha256 --yes`；旧布局提示kat manage migrate（Kat ≥0.9.0）。安装后只读核验唯一新增name=kind及其它入站/全局配置/已有标记不变；Adopted全局或对应真实入站按时间戳校验、不限协议，不信installer文案。安装请求发出后超时或断连记为结果未知，只做限时只读核实，不自动重试 | test_kat_proxy、test_kat_task、test_kat_manage、test_tool_sources覆盖TLS/secret/确认/竞态/旧核/坏JSON/超限/下载SHA/无Python脚本；test_executor_decouple未来99.12.34能力不按版本门禁 |
| Kat AnyTLS / run_kat_task('anytls') | 同上、保所选协议实例/多inbound独立 | 同上；不按普通version猜配置含义 | SS外同上且原TLS/SNI/证书权限/未知TLS unsupported、Surge/Mihomo/URI与精确凭据保；未知新shape不放行。不复活VLESS/旧后端，不改现有服务 | 同Kat SS及test_anytls_existing、test_proxy_client_formats、TLS/并发/凭据全套 |
| Snell / run_proxy_tool_task('snell') | 已有shell只读snapshot＋受控snell-server -v；缺才https://snell.siaoz.si → shui1iao/Snell-Manager/snell.sh当前入口同commit/hash | 去install_snell/源码case token，版本/普通重构不阻断；其余**不换渠道/动作** | 已有不执行manager；新装后用只读快照核实配置、端口和核心版本，仅退出0不算成功，未验证服务连通；重复缺失guard后原install动作/stdin交互；保现渠道可含beta，非擅换stable。未知config/参数/失败不造节点、不覆盖旧实例，原输出/历史保 | test_proxy_readonly/no_python/ssh_stderr/install_output/client_formats及test_tool_sources/executor_decouple同commit重构 |
| BGP / run_bgp_task、直接IP入口 | 随GUKO自有telegram-bot/tools/bgp_fetch.py（依赖`guko_chart_target.py`），当前bgp.tools原图/官方路径 | 只接受完整IPv4或域名，不从文本中截取IP；域名只解析一次；整体限时100秒 | 目标/域名、原bgp.tools图与来源/占位提示、现relay和清理/历史；不是“下载任意最新插件” | test_bgp_fetch及原FullFeature/renderer套 |
| IPPure / run_ippure_task、直接IP入口 | 随GUKO自有telegram-bot/tools/download_ippure.js，https://ippure.com/?ip=…官方图 | 目标IP、评分就绪、隐藏状态和导出结果任一未确认就不交付 | 图片须能完整解码；原受控图片下载/浏览器资源规则与目标/历史/临时清理；renderer/字体/依赖仍随GUKO维护 | test_ippure_download及原FullFeature套 |

## 所有入口共用的规则

- **开关**：`ENABLE_*=false` 时，按钮、旧按钮和命令都拒绝启动新任务；已在运行的任务不受影响。
- **按钮**：绑定聊天、服务器ID及其名称/地址/端口/用户，24小时有效。Bot重启或服务器变更后失效，需用 `/list` 重开；服务器变更前的 Kat 安装确认同样失效。
- **登记与恢复**：任务启动前先持久登记，结束时先写历史再清登记。重启时未完成的任务标为中断、远端状态待核，不自动重做。同一服务器的同类任务不并行，总数受 `GUKO_MAX_RUNNING_JOBS` 限制。
- **状态分离**：执行、核实、存档、交付分别记录。存档、绘图或发送失败不改变已核实的检测结果，重发历史不重新执行。
- **历史与文件**：历史损坏或不可读时停止启动，不覆盖。每个任务使用独立结果目录；自动清理默认关闭，启用后也只处理新登记且不再被历史引用的文件。
- **输出**：本地进程输出上限2MiB，边读边计；超时或超限时保留已收到的部分并注明。

## 边界/验证口径

- 新信封format或必要命令、参数、文件路径/数据shape真的变化才需适配；不按业务字段/未知国家/普通release停，也不把可选提取失败说成检测失败。非0退出/参数拒绝明确失败或保已生成部分报告提示，不伪造成功。
- Stream安全仅支持原terminal文本+SGR，不允许OSC/游标控制/隐藏活跃传输。未运行真实业务全平台/Spotify/登录/注册/跑分/安装/TG消息。未来v99等是明确测试fixture，不是上游已发布或现场结果。
- 既有TLS、凭据、共享核、前置、用户确认、竞态、下载来源/hash、safe path、取消timeout owned cleanup与历史被动重发是安全契约，不是待删除的业务白名单。未知shape不能导出猜测节点。
- MIT/AGPL与历史上游通知完整保留，每版完整对应源码见同版本Release的源码ZIP；每次外部工具的实际版本与来源随该任务记录。正式发行不自动部署。
