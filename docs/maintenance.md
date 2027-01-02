# 工作区隔离与版本维护

同一部手机还有其它自动化任务时，可在私有 `FGO_DATA/fgo-local.json` 中设置 `"yield_lock": "other_job.lock"`，对应手机 `/data/local/tmp/other_job.lock`。此检查只读，文件名仅允许字母、数字、下划线和连字符加 `.lock`。开流、周期焦点检查、点击和滑动前均校验；锁存在或读取失败时当前控制会话停止输入。待对方任务完全结束、焦点和游戏状态复核后重新建立会话。未配置此项时不额外轮询。修改配置后重启使用旧配置的客户端进程。

## 只在项目里加载

在目标工作区放两份私有配置。使用 [share.py 生成器](sharing.md) 输出本机片段；已有配置时只合并 fgo-android 条目。不要把整个片段写入全局、覆盖别的服务器，或随公开包分享。确认工作区可信后重开客户端会话，旧会话可能仍持有先前的工具。

| 客户端 | 文件 | 验证 |
|---|---|---|
| [Codex](https://developers.openai.com/codex/mcp/) | 工作区下的 `.codex/config.toml` | 在工作区执行 `codex mcp get fgo-android`，在无关目录不应找到 |
| [Antigravity](https://antigravity.google/docs/mcp/) | 工作区下的 `.agents/mcp_config.json` | 打开可信工作区，在交互模式用 `/mcp` 检查；全局列表不能代替工作区握手 |
| 其他客户端 | 使用客户端自己的项目配置或独立配置档 | 不支持项目隔离时，不把该服务常驻全局 |

Codex 默认按 Git 根查找项目配置。若数据根本身没有 Git，可在其根目录放一个空的 `.fgo-mcp-root`，并在用户配置顶层的 project_root_markers 数组保留原有标记并加入该名称。独立子仓库作为工作区打开时也需自己的配置。仅在需要的工作区启用项目设置，不信任整个盘符。工作区配置控制工具发现，不构成操作系统访问控制。多个客户端共用同一 FGO_DATA 时，同一时刻只给一个作业控制手机。

## 更新前后的检查

在仓库根目录使用已配置的 Python：

~~~powershell
python -X utf8 -B compatibility.py --device
python -X utf8 -B -m unittest discover -p "test_*.py"
python -X utf8 -B test_battle_bridge.py --replay
python -X utf8 -B check_mcp.py
~~~

第一条省略 --device 只查电脑；加上后通过 adb 读游戏、安卓 MaaFGO 的包版本，以及手机接口、国服领主洛格雷斯宝具图和特殊技能文件的摘要，不点击、不拉取资源、不改手机。状态 ok 仅表示所查项目与基线一致；changed 表示存在差异，unavailable 表示未读到。后两种退出码为 1。基线：国服 B 服 2.129.1、安卓 MaaFGO 2.0.70、任务资源 v1.2.28、桌面接口 v2.0.61。maa68-runtime 是兼容保留的目录名，不代表当前版本。技能使用弹窗沿用单节点热修，与官方文件摘要不同。

- 游戏变化：优先复核虚拟屏分辨率、关卡名、AP、助战、宝具和结算，先跑单场，确认实际战果再连刷。新强化、外观和关卡机制不一定随包版本变化。
- MaaFGO 变化：核对任务名、接口、节点和识别模板。先备份当前镜像、接口和私有配置；在独立数据目录验证新版本，勿直接对正在运行的目录执行 setup_local.py --sync。该脚本会写电脑镜像并准备设备端 scrcpy，不能当作版本检查。不要重载会覆盖热修的手机项目。
- 通过回放和单场后再更新版本基线、验收表和 Git 提交；代码与私有镜像分开备份。Git 回退代码不会回退手机、镜像和账号。公开包用 share.py 白名单生成。
