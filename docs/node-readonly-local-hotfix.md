# 当前本地代理读取/新装边界

SS/AnyTLS已改为Kat，一个入口读全部受支持实例；Snell仍走原固定INI快照、本地-v和原Manager安装路径，新装后再用只读快照核实配置、端口和版本。VLESS只保历史名称/被动URI显示，新回调和执行能力均已移除；不卸载远端服务、不改旧history。

## Kat读取

目标只使用已有POSIX shell/systemctl/proc/coreutils；不运行Manager view/status/check、Kat程序、Python/jq或节点API，不写临时配置或自动补依赖。发现标准/kat-*单位并用实际Kat进程补自定义服务，effective unit、exe/cgroup/绝对run CONFIG链及前后快照须一致。每文件最多1MiB、配置总量4MiB、32实例/路径，超限/未知/权限/截断均固定错误；不泄快照或编码凭据。文件仅是磁盘配置，不保证内存已reload或连接可用。完全任意且停止的自定义单位若无可发现锚定，不在支持范围，不能据此证明全机未安装。

旧后端inactive/disabled残留不取代可靠Kat；旧后端运行、仅旧痕迹、无主配置或权威冲突拒绝安装。多个inbound/多个unit逐项输出；2022读ss.key，2017读ss.password，AnyTLS读anytls.password，非空users拒绝。未知TLS/ACME不猜客户端校验/SNI，标unsupported；不读私钥。节点完整分页并保存本次完整私有文本，历史重发不SSH或查新。

## Kat新安装

主入口/旧ensure或install回调只读。完整确认所选协议不存在后另发明确安装确认；绑定用户/chat/服务器/协议，10分钟单次有效，旧/伪造确认拒绝；首次展示后SSH主机、端口、用户或远端配置快照有变化也会失效。点确认后重新完整发现、前置检查及同任务身份冻结，下载前再次guard/hash；竞态发现已有节点只读或停止，不覆盖。

仅确认新装时调用Kat-Server ≥0.9.0内置 `kat manage install <kind> --host … --name <kind> [--port …] --sha256 … --yes`；按真实 `kat manage capabilities` 的manage_api/kinds/动作/布局/所用install_flags（含--name）放行，不以版本门禁。已有合法共享core绝不下载或升级；无core才冻结Kat-Server正式latest binary/同源.sha256，远端核hash后探测能力。latest仍为无manage的0.8.4时安全拒绝。缺root/Linux amd64/systemd/curl/`flock`等前置停止，不装依赖，远端不需要Python3。旧布局安装前须手动 `kat manage migrate`（需要Kat ≥0.9.0）。安装后重新只读采集真实unit/config/内核身份，核对唯一新增入站name恰好为kind，且其它入站/全局配置/已有标记不变；再次查看不提供安装；失败不自动升级/重试。安装请求发出后超时或断连，结果记为未知，只做一次限时只读核实。旧布局和独立Kat实例（含`kat-dw-ready`）始终只读；其他旧后端痕迹或归属不明时也不提供安装。

## 源码回归契约（发行时离线运行）

新Kat契约在tests/test_kat_proxy.py与test_proxy_client_formats.py，含多实例/users/TLS/编码/旧痕迹/有界帧/无Python读取/确认和安装身份。原Snell的只读副作用/版本/传输/安装交互安全断言保留。删除功能的旧VLESS正向安装期望改为明确拒绝、历史保留断言，不为追绿放宽安全。
