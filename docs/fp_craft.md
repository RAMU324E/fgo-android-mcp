# 友情点与礼装强化（实验）

国服 Android，MaaFGO 负责导航到友情池，电脑在本地视频流上识别和操作。MCP 传任务和数字回执，不传原图。已在真机核过十连、低星直喂、实际经验回读和断点续接。其余分支见[验收范围](acceptance.md)。

## 接入与预检

1. 按项目说明配置 FGO_DATA、FGO_MAA、FGO_SERIAL，刷新客户端的本地 MCP 服务。先导入**同一账号当前主包**的八列全星级礼装汇总，不能使用保管室或局部扫描。预览本身不访问设备。
2. 调用 preview_fp_craft。以下示例以黑之圣杯为例，换成自己的原生礼装 ID（不是图鉴号）。预览返回目标、经验区间、占格基线、抽数和最多消耗的友情点。最高等级必须唯一，四星上限 80、五星上限 100，目标卡必须已满破且已锁。若已达标，返回 ready=false，不生成计划。

~~~json
{"equip_id":9400480,"goal":100,"reserve":500000,"max_draws":10,"batch":10,"dry_run":true}
~~~

3. 手机已登录，1280×720 虚拟屏停在无遮挡终端。灵基一览八列、礼装强化五列等级降序、宝具强化五列、变还七列。关闭游戏内一至三星礼装自动变还（三项蓝色）；其他自动变还按客户端现有设定执行。运行时勿同时开其他任务或手动操作。
4. 用 start_run(plan_id, request_id) 启动，计划十分钟有效，仅一次。网络重试沿用 request_id。默认 dry_run=true 的任务会导航、调整筛选、读三栏占格、核卡和读余额，不抽卡、不强化、不变还。它不验证所有交易弹窗。用 get_run(run_id) 看状态，stop_run(run_id) 请求停止。tc.stop 存在时不会自动清除。
5. 实际执行须另行预览，明确 dry_run=false，使用新的 request_id。首次从十抽开始，核对结果再扩大。补宝、变还分别由 upgrade、sell 开启，均默认关闭；变还必须同时开启补宝。切勿用旧计划代替新授权。

## 执行规则

- max_draws 为总抽数（含免费十连），10 的倍数，执行范围 10～20000。batch 为 10 或 100，按缺口和三栏空位缩小。reserve 是必须保留的友情点，每次确认前核扣款及余额。只处理友情池。强化会消耗 QP，未设置 QP 预算。
- to_next 是当前距离下一级还差的经验，提供后可精算；不提供则给区间。执行以实读为准。每次强化后按实际剩余经验重算，达到或超过目标即停；成功倍率可能让非满级目标多升几级。
- stars 默认 [1,2]，可选 [1,2,3]。仅使用允许名单中的普通卡。快照里已有的低星种类整类保留，protected 可额外填要保护的礼装 ID 数组。用礼装净增量限制用量，无逐张获得时间证明。增量至少 25 张且缺口超过 18 万时优先以一星底卡搓丸子，否则直喂；满级按占格复核退料。
- 扫描候选素材和丸子底卡时，详情名称缺失、重名或不在允许名单的卡一律跳过，返回后复核卡位。无法确认详情页、强化目标或锁定状态时仍会停下。
- 只在本轮新增数量范围内检查当日低星从者。认出锁定本体后，先用可确认的同名初始副本补宝；仅已满宝的多余副本进入变还检查。复核选中位置、等级、数量和费用。缺证据保留或停机。不自动给新卡上锁，不处理技能、硬币或保管室。
- 同一执行进程复用第一次核实的锁定本体，补宝后更新。重启后重扫。游戏里的「选择排序」会将标记卡后移，不会置顶已选卡。变还时先按获得顺序核对，再按等级跨页找回选中卡并去重。翻页或等级有疑义时保留副本。
- 无可用素材、空间不足、预算耗尽会以 limited 结束，外层任务显示 blocked；查看 reason。不要为消掉提示重新派发。

## 断点与核账

fp_checkpoint(session_id) 的 session_id 始终是**第一次**启动的 run_id。重点看 phase、pending、last、remaining、draws、spent。每次确认前写 pending，核实结果才清除。已完成或 limited 的批次不能恢复。

- 确认原进程已停、签到空闲、回到游戏终端，调用 preview_fp_resume(session_id) 后再用新的 request_id 启动。沿用原预算和交易记录。已扣友情点且三栏净增吻合才补记；待定补宝或变还按占格核账后跳过本轮剩余从者操作。
- 若要保留剩余从者，使用 preview_fp_resume(session_id, keep_servants=true)。这会永久关闭本批后续补宝和变还；已提交的动作仍要先核账。该选项不会增加抽数或复位预算。
- 免费十连结果不明、合成确认后中断或跨日：先核账、重新全扫，再用 preview_fp_resume(session_id, rebase=true)。新快照时间须晚于断点；旧素材、半成品及可变还范围清空，旧保护名单保留。未确认抽数按已用额度计算，unverified_draws 和 unverified_fp 单列，spent 只计已核金额。若新快照已达标，恢复只结清记录。切号或同数量换卡不能靠占格检出，切号须终止原任务。
- 本地断点位于 FGO_DATA/fgo-runs/fp-session-*.json，包含账号信息，不要上传。

## 快照接口

外部八列扫描器生成的 player_equips.json 汇总可另存为 FGO_DATA/player_equips_日期时间.json，保留原始时间和来源。取生成时间最新的兼容汇总；同一时间内容冲突、待复核、首尾缺失或占格不符均拒绝。原生 equips_all 不能替代这一格式，扫描器及个人数据不随包分发。不能修改标志把不完整扫描当成完整扫描。

- 顶层 kind 为 equips，source 以 offline_atlas_cn_8col 开头，generated_at 为包含时区的 ISO 时间，scan_complete 与 catalog_complete 均为 true，count 为种类数。
- scan 包含 recognition_valid、top_confirmed、bottom_confirmed 均为 true，blocking 与 unresolved_identity 为空数组；visible 为可见总张数，减去 bond_owner_cards 应等于 expected_occupied。
- equips 为按原生 id 分组的数组，字段有 id、name、rarity、flag、bond_owner、copies、mlb_copies、levels。levels 是逐张等级数组。模板、原始截图和扫描证据留在本机。
