# 冠位钻研连续指挥器

在仓库上级目录运行，FGO 放在目标职阶的钻研战关卡列表，先关闭其他自动任务。此工具只处理钻研战，不进入戴冠/解放/认定战，不代购风暴罐，默认不改普通礼装。先确认本机的作业、预设冠位礼装和组队。命令默认只打印计划，加 --run 才会执行。

~~~powershell
# 杀Ⅰ～Ⅵ，已有队伍用 manual；两仪式变体按实际所选作业指定
& .\.tc-env\Scripts\python.exe -X utf8 -u -B .\fgo-android-mcp\grand_chain.py assassin --from-stage 1 --through 6 --gold 2 --id kill16 --formation manual --recipe preset/grand_assassin_shiki.json --run
# 杀Ⅶ，首通后最多再刷四次；已通关两场的情况下只刷三次
& .\.tc-env\Scripts\python.exe -X utf8 -u -B .\fgo-android-mcp\grand_chain.py assassin --from-stage 7 --through 7 --seven-done 2 --gold 1 --id kill7b --recipe preset/grand_assassin_shiki.json --run
# 弓Ⅰ～Ⅵ，仅第一场自动组队，并尝试设置作业中明确指定的非冠位从者礼装
& .\.tc-env\Scripts\python.exe -X utf8 -u -B .\fgo-android-mcp\grand_chain.py archer --from-stage 1 --through 6 --gold 2 --id bow16 --recipe preset/archer_bond.json --auto-first --equip --run
~~~

- 职阶为 assassin / archer / lancer。默认 --through 6；杀、弓可到 7，枪严格截止 6。--gold 是该链累计金果上限（默认 0）；只在已核实的 AP 不足提示后核对黄金果实条目、二次确认和数量。下发确认前即预扣预算；不使用圣晶石。每场核验关卡名、阶数、AP40、1 罐、库存。首次通关要求列表显示 0 次；Ⅶ复刷要求已完成次数与进度一致。初次若在确认页会先取消回列表校验次数。
- --recipe 对应 list_battles 的精确键，默认 preset/grand_<职阶>.json；自动校验职阶和冠位助战，不接受普通解放作业。--formation auto 每批会重组队伍，manual 可能换位。--auto-first 优先于 --formation：按本链已确认胜场数判断，首次胜利前仅下发单场自动组队，之后改为 manual；断点续跑不重置。--equip 仅在自动组队时开启非冠位从者礼装配置，手动批次保持原礼装。冠位礼装仍须游戏中预设。续跑必须沿用原开关，旧断点两项默认关闭。
- 原生战斗每批单独启动。Ⅰ到Ⅵ和Ⅶ首次各 1 场；Ⅶ复刷按当前 AP、库存和总次数取最小值，原生内部连续出击不补体。Ⅶ列表次数缺失、两次读数不一致、与进度不符，或确认页 AP 读不清时停止。杀阶Ⅲ～Ⅵ及Ⅶ已分别有 4/4、5/5 实机记录，其余职阶仍需现场校准。
- --at-ready 表示操作人已核实首次助战或队伍页的关卡与次数，跳过首次列表和确认核验，仅适合人工交接；不得用于跳过Ⅶ复刷次数核验。--after-win 表示从前一场首通奖励页接管。二者不要混用。
- 状态和事件：FGO_DATA/fgo-runs/chain-<id>.json 和 .jsonl。--resume 使用同 id 和原始命令参数，保留已确认胜场、金果和待核任务。需要中断，在 FGO_DATA 创建 tc.stop；确认子进程退出再移除。脚本重启会先查遗留 run_id，确认实际 PID 退出后再读游戏；不要并行运行手机端任务或其他控制器。
- 仅在原生编队校验 not_on_formation_page、0 进战和 0 胜、对话框标题/职阶/关闭文字同时确认时，才关编制提示重试一次。团灭、其他异常、缺罐、超过预算、确认内容不明均停止，不点续关或撤退。即使原生结算中断，也只按明确 victory 数计算，部分完成需复核。
- 离线验收：在仓库上级运行 .tc-env/Scripts/python.exe -B fgo-android-mcp/test_grand_chain.py，依赖本地 tc-*.png 校准图，所有输入均被模拟。
