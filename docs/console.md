# 星轨：运行台、任务日历和模板识别

三个模块只处理本地文件。不需要接手机、启动 MaaFGO 或调用外部服务。已注册主 MCP 后，客户端可直接调用下方 9 个工具。工作目录为仓库根目录，使用项目的 Python 环境。

## 只读面板

~~~powershell
python console_tools.py --port 8765
~~~

打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)，按 Ctrl+C 关闭服务。面板仅绑定本机，页面无外部资源。每 5 秒读取一次本地数据；切换浏览器标签时暂停，也可手动暂停刷新。面板不提供点击手机、交易、编辑日历、查看图像等 HTTP 接口。需要更换端口时在命令中替换即可。

- **最近任务**：读取 `FGO_DATA/fgo-runs/active` 指向的批次，显示实际胜场、目标、识别状态和异常原因。纯编队不显示战斗进度。胜场总计只汇总各批次已记录的 `wins`。选中批次后，最近十条事件和掉落明细一起切换并继续刷新；顶部仍为当前批次和全局胜场。按「跟随最新」恢复当前日志和近期全部掉落。超过 150 秒未更新提示检查日志，不自动认定任务死亡。
- **任务日历**：显示待办、剩余场次、截止时间和提醒；只显示前十项，其他可用 `daily_brief(offset=10)` 查询。
- **仓库趋势**：对比最近两次观察到的完整 `material-scan.json`。时间戳统一为北京时间，忽略未来、无效或明确未完成的快照，排除 OCR 待核道具与无效数量。初次读取如有同一时间戳的 `库存实扫-*.csv`，使用表内历史基准。缺失数量标「—」，不会算成 0。净变化包含使用、兑换、奖励，不直接归因于作战。
- **掉落统计**：只接受 `events.jsonl` 里显式记录的 `drops`，如 `{"run_id":"0123456789abcdef","wins":1,"scene":"victory","drops":{"英雄之证":2}}`。相同批次、胜场序号重复上报时保留最后一份非空明细；统计窗口限日志尾部 1 MiB，显示数量最多的 20 项。未采集数值时显示暂无明细，不会把「进入掉落页」当作掉落数量。

用 `job_summary(run_id="",offset=0)` 读取最近 8 个批次与 10 条事件，指定 run_id 时日志与掉落限定到该批次。历史批次没有 JSONL 时回退到带时间戳的本地日志行。`inventory_changes(query="",offset=0)` 按名称过滤，返回 16 条 [道具, 当前值, 净变化]。

## 排程与预算

日历和模板在 `FGO_DATA/fgo-runs/console/console.sqlite`，可由不同客户端共用。面板和 `inventory_changes` 每次遇到新完成时间戳会自动归档扫描值；批处理环境建议在每轮完整扫描后调用一次 `inventory_changes`。也可在扫描程序中直接调用 `console_plan.remember_scan(scan_dict)`。任务与模板 ID 只允许英文字母、数字、下划线和短横线，最长 48 字符。

以下是 MCP 调用参数示例，日期和余额应以实际情况替换：

~~~text
calendar_set(task_id="01-assassin", title="杀阶钻研", due="2026-12-29 13:59", runs=11, ap_per_run=40, pods_per_run=1, seconds_per_run=180, remind_minutes=120)
calendar_set(task_id="02-archer", title="弓阶钻研", due="2026-12-29 13:59", runs=11, ap_per_run=40, pods_per_run=1, seconds_per_run=180)
calendar_set(task_id="03-lancer", title="枪阶Ⅰ至Ⅵ", due="2026-12-29 13:59", runs=6, ap_per_run=40, pods_per_run=1, seconds_per_run=180)
daily_brief()
farm_schedule(ap=60, pods=6, green=11342, remaining_shop=21, gold_limit=8, green_floor=3000, buy_limit=19)
calendar_progress(task_id="01-assassin", completed=2)
calendar_set(task_id="daily", title="核验每日奖励", due="03:50", seconds_per_run=30)
~~~

1. 一次任务填写完整北京时间；仅写 HH:MM 即每天重复，排程只取当前游戏日的一次。国服游戏日从 04:00 开始，日常任务的 `04:00` 表示本游戏日结束。凌晨 03:59 时，每日 `04:01` 已过期；若指两分钟后，请填完整日期。重置时只清零每日进度。到达截止时刻即过期，恰在该时刻结束的场次仍可排入。同截止时间按 ID 排序，可用数字前缀决定先后。
2. `calendar_progress` 写入已核对的**累计完成数**，重试不重复增加。日程不会从其他批次猜测进度。用 `calendar_progress(task_id="daily",completed=0,action="archive")` 清除本地待办及其进度，不影响游戏。
3. `farm_schedule` 从当前时间按截止时间、ID 顺序估算，每个待办代表连续的同一类操作，按现有 AP、风暴罐、金果上限、绿方块保留量、商店库存和购买上限逐场模拟。默认每 5 分钟回复 1 AP，金果补充上限值 145 AP，04:00 增 3 罐且不超过 9，绿方块每罐 10；`max_ap`、`minutes_per_ap`、`pod_price` 可改。仅在资源不足时等待自然回复，若希望保留免费罐收益请明确设 `buy_limit`。返回可排场次、资源消耗、当前罐数在次日重置前需清理的数量，以及未排原因。估算不假定升级回体、掉落、特殊活动、队伍已解锁或最短动画时间，最多推演 32 个待办 / 5000 场。
4. 每场开始时扣除资源，至多使用一枚金果，结束时间精确到秒。任务无法按时完成下一场时，保留已经排入的场次，跳过不可行的等待。每项的 `buy_pods` 是合计数；`buy_batches` 按重置和 9 罐上限拆批。例如 `[2, 9, 1]` 表示罐数归零时先换 2 罐，之后每次用尽手头的罐（含重置补给）再按顺序换 9 罐、1 罐。模拟截至最后排入场次结束，`lost_to_cap` 只统计这段时间内实际遇到的重置。
5. 这些接口不执行消费，不会自行启动游戏。提醒通过面板和 `daily_brief` 返回，未注册系统定时任务。其他 harness 可在自己已有的计划任务里运行 `python console_tools.py --brief` 获取 JSON。

## 新画面的本地模板

~~~text
template_list()
template_learn(template_id="no_pods", source="tc-nopods", roi=[316,175,320,119], negative="tc-repeat")
template_match(source="tc-nopods", template_id="no_pods")
template_match(source="tc-repeat", template_id="no_pods")
template_match(source="latest")
~~~

`latest` 是运行进程的最近检查点，不是实时画面；`tc-名称` 读取 `FGO_DATA/tc-名称.png`，其他 ID 读取 `FGO_DATA/fgo-runs/references/ID.png`。示例需本机已有对应素材。坐标以 960×540 为准，ROI 为 [左,上,宽,高]，长宽各至少 12 像素、总面积不超过 120000。旧 3200×1440 横屏、1440×3200 竖屏按历史预览位置裁剪，其他输入使用 16:9。

录入时本地只保存裁图，拒绝纯色区和与反例近似的模板。同名更新需显式指定 `replace=true`；最多 128 个。匹配默认在 ±12 像素内搜索，归一化相关系数不低于 0.90 且平均绝对误差不高于 25 才判定命中；建议用多张不同亮度、进度、相邻界面的正反例复核。识别结果只有标签、分数、偏移和误差，**不提供任意点击或动作注入**。如需让流程依据模板操作，应在业务侧独立核对场景、资源、动作白名单和回执。

离线回归：`python -m unittest -v test_console`，使用临时数据和随机回环端口，不连接实机。
