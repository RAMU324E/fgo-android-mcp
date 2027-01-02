# FGO Android MCP

通过本地 MCP 连接电脑和 Android 上的 MaaFGO，提供作业预检、编队与战斗、库存查询、养成规划和只读面板。非官方项目。

**先读[安装和客户端配置](docs/sharing.md)及[验收范围](docs/acceptance.md)。** 本仓库只包含通用工具和示例预设；使用者需自行准备运行环境、设备配置和实机标定图。请把账号数据放在仓库之外。

Windows / 国服 B 服 / 已登录 MaaFwVirtualDisplay（1280×720）。当前兼容检查基线为 Android MaaFGO 2.0.69、Windows 库 2.0.61。独立的本地 stdio MCP；不修改 APK，不重载 MaaFGO 项目。接口参照 [MaaFGO 2.0.68](https://github.com/xlxyvergil/MaaFgo/blob/v2.0.68/agent/maafgo_mcp.py)，不使用 MXU 配对协议。MaaFGO 的项目资源和脚本保留在本地运行目录，未复制到 Git。

## 快速入口

- [友情点与礼装强化（实验）](docs/fp_craft.md)：preview_fp_craft 估算经验并限制抽数，fp_checkpoint 查断点，preview_fp_resume 恢复。默认仅预检，补宝和变还默认关闭。需要外部八列全量礼装快照。

[仅在项目加载与升级检查](docs/maintenance.md) · 只读检查：python -X utf8 -B compatibility.py --device。

见 [逐项验收表](docs/acceptance.md)，区分实机跑过、离线验证和需要接管的功能。

- [共享包与 Antigravity / Claude / Codex 接入](docs/sharing.md)；只分发公开包。私人标定、实扫、日志和本机配置留在数据目录。
- [通用战斗与编队](docs/battle.md)；manual 可能换位并保存，auto 可重建队伍。进入目标助战页后用 list_battles、preview_battle、start_run。复用 Chaldea 作业，开战前校验摘要。杀阶备选 preset/grand_assassin_shiki.json（鬼一 / 两仪式 / 光狐）。
- [在线找队与仓库匹配](docs/battle.md#按关卡找共享队伍)：search_chaldea 按关卡和阶段查公开队伍，preview_chaldea 核对库存、条件伤害、首回合充能和原生转换，save_chaldea 保存为本地作业。三个工具只向 Chaldea 查询公开数据，账号留在本机，不出击。
- [BBC 作业和十队接力](docs/battle.md#社区作业与十队接力)：preview_bbc 预检本地 BBchannel 配置，save_bbc 仅保存新作业；relay_check 查重、比对库存、估算末波剩余回合。三项均离线，不操作手机。
- [账号、养成、Atlas 伤害与队伍](docs/account.md)；[面板、日程与识别](docs/console.md)；[接力记录](docs/progression.md)。启动只读面板：python console_tools.py --port 8765。
- preview_grails 限已核准的三位五星，从已选从者强化页面开始，按每 2 级复核姓名、等级与圣杯弹窗。不会领礼物。运行结束读 verified_level。
- [钻研战连续爬塔](docs/grand_chain.md) 使用独立指挥进程。它运行期间不要从其他客户端发起新任务。

## 后排和牵绊

普通周回和钻研默认先看六个位置，优先补入同职阶、有牵绊成长空间的三位自有从者。空后排不产生牵绊。校验 COST、支援、礼装及位置后再启动。通用示范预设中的 null 表示未指定，自动编队会清空对应位置；不等于自动保留原后排。把账号专用作业放数据目录 recipes/，不要把私人库存打进公开包。缺可核实牵绊时不能把扫描 0 当作真实等级。

## 设备与操作

从可信项目配置加载 fgo-android，新会话可查 get_context。手机端保持虚拟屏在线，勿与手机「开始任务」或其他控制器并行。游戏无需显示在物理屏上。仅虚拟屏聚焦 FGO 时允许输入。采集为 scrcpy 3.3.4 视频流，触控走控制套接字，ADB 只做设备、转发、焦点和启动管理。模型不参与逐帧决策。

- 查现场：game_state(ocr=true)。运行中返回上一次场景切换，不抢控制权。故障才用 game_peek(x,y,width,height)；以 960×540 计，区域不超过 20 万像素，JPEG 不超过 30 KiB。
- 导航：open_menu 打开终端、强化、编队、商店、个人空间之一；无原始触控接口。preview_resources 预览绿方块风暴罐（pods，数量 1～9）或冠位盘剩余路线（caster_board、assassin_board、archer_board 各 7 个，lancer_board 4 个；先备好该职阶私有标定，数量指还要开的节点数）。术/杀/弓按 400 结晶、枪按 180 结晶留 20 验证，不接受余额不符。七节点顺序：技、迅、力、额外攻击、御主技能、每回合获得宝具值、强化解除耐性。按实际确认框核对成本与余额。
- 查资料：inspect_task 按名称搜索手机的任务、选项和可选值；inventory 查 materials / servants / equips。budget 按最近一次完整扫描与预留线核算，缺失不估算。首次扫描无需人工清单；仅在无扫描时读取兼容的旧清单，日期未知（as_of 为 null）。**不是实时库存**。
- 战斗：从术阶钻研列表、已核实的术阶助战页开始。preview_run(mode="climb",max_runs=1,gold_limit=0) 推进首通；repeat7 重刷术Ⅶ；turn 仅接当前首回合。仅适用于自有黑杯梣、助战 120 五宝黑杯梣、冠位术呆、极地服，第四位梅林。使用 1228_caster.json 及 MaaFGO 作业转换器；本地处理补刀、结算和连续出击。其他职阶需要独立模板与验证，不套用此作业。金果按批限额；禁止圣晶石。
- 执行：先 preview_run 或 preview_maintenance，检查计划后用 start_run(plan_id,request_id)；同一请求重试使用同一 request_id。get_run(run_id) 查状态，stop_run(run_id) 请求停机。也可在数据目录创建 tc.stop，下一次输入前停止。每次只允许一个工作进程。blocked 时核实现场，按尚未完成的数量另建计划。术阶旧循环按掉落计胜；通用原生战斗只在 BattleResult 明确胜利时计胜，仍需另验结算。
- 维护：preview_maintenance(action,targets,name)。inventory 传 []，从终端按原生默认扫描从者与四五星礼装；equips_all 传 []，只取消礼装的星级限制，不增加模板，低星页可能触发识别失败。不要用未完成扫描覆盖有效库；materials 传 []，从「持有道具一览」顶部扫描，scan_results 分页查值。扫描至连续两次滚动不动，重复冲突不写入有效数据。OCR 仍可能有漏项、错字，不能以漏项推断库存为零。
- 当前选定从者：level 传 [目标等级]；skills 传 3 个目标等级；append 只允许已解锁的追加二（魔力装填），传 [0,目标等级,0,0,0]。不得通过手动点击或其他脚本解锁、切换或强化其他追加。310 仅指三个主动技能。单槽可传 single_step=true，将强化和确认各限一次；仍需先确认当前等级，完成后回读。要求画面可见从者名并填写 name。sell_exp 只指定单一星级，如 [4]，max_cards=1～5，默认只预选 1 张，到确认框停止；见 [限量预选](docs/exp_sale.md)。各项实测范围见逐项验收表。启动前核对对象、消耗及预留，完成后核实际数值。Maa 返回成功仅表示流程结束。

## 运行和恢复

PowerShell 在仓库根目录执行（Python 3.11，已安装平台工具，已连接手机并建立虚拟屏）：

~~~powershell
python -m venv --system-site-packages ..\.tc-env
..\.tc-env\Scripts\python -m pip install -r requirements.txt
..\.tc-env\Scripts\python setup_local.py --sync
..\.tc-env\Scripts\python check_mcp.py
..\.tc-env\Scripts\python replay.py
python share.py client --for codex --output ../codex-fgo.toml
~~~

FGO_DATA 默认仓库上一级，含 tc-*.png 本机标定参考图、maa68-runtime、fgo-runs、scrcpy-server-v3.3.4。首次在别的机器使用需一同迁移标定图和台账。FGO_MAA 指向 Windows 版 MaaFgo 安装目录（Windows 库、ONNX 和编队转换器），FGO_SERIAL 必须指定已连接的设备序列号；也可以在 FGO_DATA 下的 fgo-local.json 设置 maa 和 serial。setup_local.py 校验 scrcpy 下载散列，复制手机 pi/agent 和 pi/resource 到电脑，核对字典后使用 Windows ONNX。无需重新加载项目。日志按 run_id 存在外部 fgo-runs；仅滚动保留 latest.jpg。check_mcp.py 通过真实 stdio 客户端测试，不执行消费。replay.py 离线校验场景和旧库存档案。

依赖：[scrcpy](https://github.com/Genymobile/scrcpy) · [MaaFramework](https://github.com/MaaXYZ/MaaFramework) · [MaaFGO](https://github.com/xlxyvergil/MaaFgo) · [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)。
