# 账号、养成与伤害

这组 MCP 工具只访问本地数据，不接触手机。先调用 `account_sync()`，或直接查询；每次账号查询都会核对数据源。离线计算无需启动 MaaFGO。全套依赖 Python 3.11 标准库；MCP 注册使用主程序已有的 SDK。

## 本地档案

- 一个账号使用一对专用的 `FGO_DATA` 和 `FGO_MAA` 路径。SQLite 位于 `FGO_DATA/fgo-runs/account.sqlite3`。切换账号时两个路径同时切换，否则会合并来源。不要把账号数据打包进脚手架。
- 读取 `FGO_DATA/fgo-runs/material-scan.json`，以及 `FGO_DATA`、`FGO_DATA/maa68-runtime/config/Inventory`、`FGO_MAA/config/Inventory` 中的 `player_servants.json`、`player_equips.json`。自动回溯数据根和 Maa 上一级的带日期 JSON，以及旧的 backup-1223 目录。无效、未完成、重复 ID 的文件不覆盖旧记录。每次扫描后在下一次覆盖文件前执行 `account_sync`，历史保留原始行，但查询只输出摘要。
- `account_query(kind="servants",query="卡斯特")`：按名称或精确 ID 查询最近成功的扫描，每页 12 条，offset 从 0 起。kind 另可为 equips 或 materials。材料名称沿用扫描中的原始 OCR 文字；识别名称不等于去重后的实际种类数。来源有误时先复核再记账。
- `account_query(kind="servants",query="604200",detail=true)`：按从者或礼装 ID 查最近 8 次命中及已核实字段；材料传完整名称。列表里 count 是扫描值，修正后以详情的 values 和 provenance 为准。扫描里的标签、模板张数、0 羁绊均不代表已核实的等级、宝具或羁绊。未命中不代表未持有。
- `account_record` 仅记录实机或用户确认的事实。示例：`{"kind":"servants","code":"604200","fields":{"level":90,"ascension":4,"grails":0,"skills":[10,10,10]},"source":"实机详情页","observed_at":"2026-12-28T15:00:00+08:00"}`。这是示意数据，不要代入账号。可选 copy 区分同一从者的不同副本；默认 main。未传时间按当前时间，未带时区按东八区。新记录覆盖相同字段；传 null 清除错误事实，不删除历史。数组按整组替换。材料仅 count；礼装可填 level、limit_break（0 至 4）、copies、atk；从者可填 level、np、bond、bond_limit、ascension、coins、grails、fou_atk、fou_hp、grand_nodes、grand（0/1）、atk、skills、append。硬币按从者 ID 共用，记在 main。材料的后来扫描可更新手工值。

列表与详情都按指定的 copy 读取核实字段。未来日期、未完成或损坏的扫描不会覆盖历史。材料扫描的 review 表示识别冲突，旧的手工值不能再用于养成预算；重新确认后可用 account_record 补录。未曾出现在扫描中的手工项目（如 QP）不会仅因漏扫失效。

素材扫描使用内置 Atlas 数据核对养成素材名称，不需要预先建立库存文档。疑似错字会换两个裁切范围复读，只有两次均精确读出同一候选名才采用。无法确认的近似名称和数量冲突进入 review。Atlas 不提供账号持有量。

inventory 按扫描内容中的时间选择从者和礼装记录。材料 inventory 和 budget 读取完整扫描，排除 review；无扫描时才使用旧格式人工清单（as_of 为 null，表示日期未知）。两者都不可用时，请先扫描。budget 与 growth_plan 共用预留规则，但 budget 只核对该份库存快照，不读取 account_record 修正。

## 养成预演

`growth_plan` 只算账，不启动强化。一次合并 1 至 6 个目标，重复从者须区分 copy。示例：

~~~json
{"plans":[
  {"id":"604200","start":{"level":90,"ascension":4,"grails":0},"goal":{"level":100}},
  {"id":"200200","start":{"skills":[8,10,9],"append":[null,0,null,null,null]},
   "goal":{"skills":[10,null,10],"append":[null,10,null,null,null]}}
],"reserve":{"传承结晶":10}}
~~~

start 为本次假设；未填则读取 account_record 实测记录，不把缺项补 0。ascension 是突破次数 0～4，grails 是已用杯数，不是当前等级上限；技能数组长度 3，追加数组长度 5，追加 0 表示未解锁，目标 null 跳过该位置。xp_into_level 可填当前等级内经验，缺省按 0 算。自动加入升级所需的前置突破；特殊剧情成长、未知表项会停止计算。

逐级计算进阶、技能、追加硬币、圣杯 QP、经验及 100 级后每杯 30 硬币。经验为目标差额，不是狗粮张数；未含喂卡 QP、经验加成、特殊活动优惠。covered_listed_costs 仅表示已列项目在有记录的余额内。未记录的币或 QP 单列 unknown。预留使用 account_growth.RESERVE，遗灵盒全锁；传 reserve 只能抬高预留，不能降低。示例：普通五星满破 90 零进度、0 杯至 100 需 5 杯、55,000,000 转临 QP、8,163,000 经验。

当前等级应符合已突破次数；等级卡在当前上限时，xp_into_level 必须为 0。

## 组队检查

先 `atlas_lookup(servant_id=304800)` 查技能及宝具的真实 ID，避免混淆强化前后或不同形态。skills 的 values 是 Atlas 百分之一 NP 点，10000 即 100%。`team_check` 中位置从 1 算，initial_np 则直接填百分数：

~~~json
{"slots":[{"id":602500,"initial_np":50,"support":true},{"id":604200,"initial_np":0}],
 "casts":[{"slot":1,"skill_id":2203650,"level":10},{"slot":2,"skill_id":905550,"level":10,"target":1}],
 "np_order":[1],"cost_limit":114}
~~~

只算首回合所列技能的直接 gainNp，初始 NP 由调用者按实际礼装、追加和星图填入。raw_charge 是未截断的加法，不是最终面板。未模拟减充、封印、随机判定、换人、CD 与宝具回收；队伍 COST 不计助战、礼装需指定 ce_cost。缺失从者或礼装只提示复核。枪妖兰的 ascension_form 指展示再临：一二再临传 1 或 2 及 888550；三再临传 3 及 888575，后者没有该自充。梣三技能首回合默认不可用。

组队时相同 ID 的两名从者须有一名标记 support。相同目标有多项直接充能的技能会提示核对条件；计算仍按各项均生效的假设相加。

## 宝具伤害

输入的是**条件场景**。用 `np_damage` 的 scenario 参数，例如下例复算攻略 LB3：

~~~json
{"scenario":{"servant_id":300800,"np_id":300802,"np_level":5,"level":120,"oc":4,
 "enemy_class":"caster","enemy_attribute":"human","hp":5395143,"bonus_atk":6500,
 "attack":1350,"card":1700,"power":1500,"np_buff":1800,"oberon":true,"trait_hit":true,
 "extra_multiplier":1200,"flat":500}}
~~~

- 全部增幅按千分数；1000 = +100%。attack 合计攻防区，card 合计色卡区，power 为威力特攻区，np_buff 为宝威区；oberon 只翻倍一次宝威。bonus_atk 是芙芙、礼装、冠位等附加攻击值。固定伤害平加 flat。额外乘区 special、damage_taken、extra_multiplier 默认 1000，即 ×1。
- 自动读取裸攻、宝具等级倍率、色卡、职阶补正、双方职阶与阵营关系。trait_hit 为 true 时，使用指定宝具及 OC 的独立特攻修正；不与 special 重复填。**宝具前置效果、被动、场地、星图、技能和队友效果都要手填在各自区间**。返回 pre_effects_not_auto_applied 便于核查。未支持叠层、动态 HP、多段特殊倍率和非伤害宝具，不推断敌人特性、即死、战续和特殊耐性。miss_pct 只统计该发宝具未击穿目标 HP 的乱数比例。
- 使用有理数计算 900～1099 共 200 档，最低及最高值分别为 minimum、maximum；at_1000 为攻略倍率 1.000，mean 为 200 档均值。游戏内部逐段截断会带来少数点数差异，不能用此结果保证临界值一击必杀。首次计算自动执行 `damage_calibration`，任一锚点偏差达到 0.5% 即停。来源：[BV1YRUdzXEWQ](https://www.bilibili.com/video/BV1YRUdzXEWQ)，LB3 #02、LB5 #01 和 LB6 #18。三组对照分别为 6656803/6656804、14792285/14792286、6388655/6388655；对应输入见 account_combat.calibration。

## 更新与验证

`account_atlas.json.gz` 是 2026-12-28 从 [Atlas Academy CN 导出](https://api.atlasacademy.io/export/CN/) 提取的精简数据，只含计算所需的字段和来源哈希，不含图片及账号信息。重建：`python account_atlas_build.py`（联网）；已有 JSON 可用 `--cache <目录>`，只下载缺少的表。重启 MCP 进程后生效。独立验证：`python -B -m unittest test_account`，仅用临时数据库，不连接手机。
