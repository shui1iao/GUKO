# 可选集成

这里的脚本不属于 GUKO 默认功能，也不包含在 Docker 镜像中。

## `update_from_nezha.py`（实验性，默认不启用）

把 Nezha 面板的服务器合并到 GUKO 清单：

- 只新增或更新来自**同一个面板**的条目，不删除、不重排任何服务器，也不改动手动添加的服务器。
- 不修改已保存的 SSH 地址、端口、用户和凭据。
- 新条目与现有名称、别名、ID 或 SSH 目标冲突时，整次同步停止，不写入。
- 快照为空、格式异常、ID 重复、读取中断，或已有条目的 UUID 改变时，同样停止且不写入。
- 设置了面板账号后，管理接口读取失败不会改用公开数据。
- 写入前自动备份清单为 `servers.json.bak-*`。

在源码目录中运行，建议先停止 Bot：

```bash
export GUKO_INV="$PWD/data/servers.json"   # 旧布局为 $PWD/servers.json
export NEZHA_URL=https://nezha.example.com
export NEZHA_USER=...                      # 账号和密码要么都填，要么都不填
export NEZHA_PASSWORD=...
python3 optional/update_from_nezha.py
```

请在宿主机上对实际文件运行。在容器内对单独挂载的 `servers.json` 无法原子替换，脚本会报错并保留原文件。
