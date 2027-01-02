# 本地战斗桥

幕间等单次 direct 作业可显式传 skip_story=True，允许原生任务跳过剧情和选择对话选项，默认关闭。仅支持 count=1。不会自动购买体力。弓闪三技能需通过幕间「天之理」升级为巴比伦宝库 EX；收藏家 EX 即使 10 级也没有自充。

用 Android MaaFGO 的任务定义与资源（已核对 2.0.68、2.0.69、2.0.70）、Windows MaaFramework 和虚拟屏控制器。单独的工作进程绑定一次，不和手机原生任务并行。无需重载手机项目。

手动编队多场连续出击时，游戏可能在自动进战前短暂显示「开始任务」。进入编队处理后等 1.2 秒再核对：战斗主界面出现则交回战斗流程，仍有开始按钮才执行核队；加载中继续等，最多 30 秒。该分支用两次误停的进场画面和正常编队页做过离线回放。

1. list_battles(query, offset) 查本地作业，键来自 preset/（随仓库）、local/（FGO_DATA/recipes）、android/（已同步镜像的 config/Battle）、desktop/（FGO_MAA/config/Battle）。不接受 URL、任意路径、无明确助战的队伍。
2. preview_battle(recipe="preset/grand_assassin.json", source="direct", formation="auto", count=1, equip=False) 预览。确认位置、已选关卡和资源后，用 start_run(plan_id, request_id)，get_run(run_id)，stop_run(run_id)。文件变更后必须重新预览。
3. direct 从助战、无弹窗队伍确认或战斗主界面开始。队伍确认和战斗中不会重新挑选助战；战斗中不会回退重编队。请自行核对当前关卡和难度，direct 不能从作业名或 JSON quest ID 验证现场。formation 从队伍确认页或配置变更编辑页自动编队，不出击，要求 formation="auto"、count=1。
4. 从终端导航：daily 用 region="冬木", quest="宅邸残迹"；gate 用 region="种火", quest="弓术60", level="60"，或 region="修炼场", quest="剑80", level="80"，或 region="QP", quest="LV60"；grand 用 region="杀", quest="100⭐⭐"（Ⅵ）或 "100⭐⭐⭐"（Ⅶ）。其他选项查 inspect_task。未开放的关卡不要导航。首通Ⅰ～Ⅴ、解放战均需先选关，再 direct。多场只刷同一关，不自动爬塔。
5. grand 在预览及执行时核对冠位助战标志与所有已填槽位的职阶。枪阶导航仅允许Ⅵ，改名的作业也适用。预览 np_order 使用从 1 开始的槽号，"any" 表示任意可用宝具。
6. 默认 manual 校验现有队伍，**位置不符时会换位并保存**，不核对自有礼装和宝具等级。auto 可能解散重建当前队伍，即使 equip=False 也可能更换御主礼装。equip=True 时尝试编成普通礼装（缺满破会尝试普通版）。自有冠位礼装须事先在游戏设好。仅原生关闭冠位礼装弹窗节点可在虚拟屏聚焦 FGO 且通过画面检查时发送一次 Esc。
7. 运行前将本机全灭续关三选项参考图放在 FGO_DATA/tc-defeat.png（960×540 或 1280×720，完整游戏画面）。缺图、无法解码、尺寸错误或选项区域空白会在启动控制器前阻止执行。禁止石头、补体、茶壶、随机兜底、梦火、满羁绊自动换人和失败撤退。识别失败查看最近场景，按剩余场数重新预览。wins 只记录原生 BattleResult 明确 victory；不表示领完掉落，批次完成还要求整个管线成功。全灭停在现场，不能用 StopTask 的成功状态推断通关。

## 一次性关卡返回迦勒底之门（可选）

仅供持有设备锁、已连接受保护视频流的本地调用方。在**选关前**用完整标题包住现有选关步骤和一次 `direct` 作业，同一 Python 上下文内有效。例：

```python
from battle_runtime import one_time_gate

with one_time_gate("魔术礼装关卡·冬日便装"):
    # 在此沿用调用方的选关步骤，进入已核对的助战页或队伍确认页
    run_single_battle()  # 示例占位：调用方封装的单场 battle_runtime.run
```

该上下文只读核对门列表，不代选关。仅支持国服门列表顶部第一项、最多三条能完整识别的体验关卡或魔术礼装关卡。选关前标题或布局不匹配即中止。普通作业和 MCP 预览默认沿用原流程。

若已明确胜利且同场「作战成功_结束战斗」成功，唯一失败链是「结算-活动报酬返回地图」的 ClickKey 111 和外层「原生自动战斗_多次入口」，则只读复核两个不同视频帧。两帧须稳定显示门标题、关闭、菜单、列表顶部与每日任务，排除已知遮罩，并且每日任务前的入口恰好少掉目标、其余顺序和名称不变。通过后记 `gate return; rewards unverified` 和一次 `battle complete`，不增加胜场，`rewards_verified=False`，不推断奖励种类或数量。证据不全时保留胜场、记录 `victory; settlement unverified` 并报错；应人工核对，勿据此重打。不额外发键、点击或重试。

离线复测：将 `FGO_GATE_REPLAY` 指向含 12 月 29 日三对报错截图的本机 `on_error` 目录，按下文运行 `test_battle_bridge.py`。体验关仅出击前的 OCR 结果为模拟，两个礼装关用上一组实图作前态。截图不随包分发。

## 按关卡找共享队伍

新版项目 MCP 的三个入口可独立使用，不需安装 Chaldea、FBB 或 BBC。只读取 [Chaldea 共享队伍](https://docs.chaldea.center/zh/laplace/team) 的公开接口；网络请求只含关卡、阶段、排序分页或队伍编号，不上传账号、库存或战斗记录。搜索并非实时国服开放清单，国日服进度、敌方配置、活动增益和强化版本要另核。

1. `search_chaldea(quest_id=94146537, phase=1, sort="upvotes", limit=5, require_owned=True, hide_shortfalls=True)`。quest_id 是关卡编号，不是队伍编号。可省略 phase 查全阶段，按返回的 phase 核对。sort 为 upvotes 或 latest，每页 1～10 份；翻页传 next_offset。默认仅在本页内优先排列无结构问题、持有证据较全、缺口少、少依赖发牌的队伍；rank_by_box=False 保留服务端热度或时间顺序。页内无候选仍可翻页。
2. `preview_chaldea(team_id=72098, initial_np=[0,20,20])`。这是演示值，不代表你的现场。cards 的 2蓝、3宝、2宝 表示当前前排 2 号蓝卡起手，再依次释放 3、2 号宝具，最多显示前 8 回合。暴击、特殊选择和模拟出的面卡不保证能复现。原作业没标助战时用 support_slot=1..6 显式指定，不能覆盖已有标记。前排不满、重复自有、无助战、未知执行扩展、缺助战礼装模板、转换丢动作等会被拒绝或列入 blockers。预览会在独立进程中加载本地 MaaFGO 镜像与 PC 运行库离线校验，不连接手机。
3. `save_chaldea(team_id=72098, review_digest=预览返回的完整摘要)`。如果预览补了 support_slot，这里重复同一参数。重新下载、校验并核对内容；允许保存低于模板的作业供研究，不会覆盖不同文件、生成战斗批次或自动出击。作业位于数据目录 recipes/，不随公开包分发。战斗时用 `preview_battle(recipe=上步的recipe, count=1, formation="manual", equip=False)` 再核关卡、助战、礼装及后排；先验证单场胜利与结算。

**看懂筛选结果**：require_owned 只查自有从者和礼装 ID 是否有持有证据；hide_shortfalls 排除已知低于模板或有阻断的队伍。二者均不保证能通关。missing 是低于模板的提示，unknown 是证据不足，搜索页显示条数，不是缺卡张数。未扫到的 ID 单列 unconfirmed_servants 和 unconfirmed_equips。使用最近有效扫描与已记录的主副本事实；检查模板明示的等级、宝具、技能、追加、芙芙、冠位及三槽礼装数量、满破与等级。servant_cost 只算自有从者，不含礼装。核对空后排、御主服、实际技能强化、展示再临、星图和助战是否能借到。

**看懂模拟结果**：charge 按模板的技能 ID 和等级，只加首回合直接充能。required_initial 为每位要放宝具的从者所需起始 NP；输入实际三人初始百分比后才算 shortfall。枪妖兰显式给 melusine_form=1/2/3。换人、重复施法等不可靠情形拒估。选填 damage，例如 `{"slot":2,"enemy_class":"saber","enemy_attribute":"star","hp":200000,"bonus_atk":1000}`，用原编队该位置的模板等级、宝具 ID 和宝具等级计算一发宝具的 200 档乱数，margin 为最低伤害减 HP。额外攻击力、被动、技能、宝具前置及场地效果均须按[伤害口径](account.md#宝具伤害)给出；未填增益按零。不会自动读取敌人或模拟整个关卡。

## 社区作业与十队接力

项目 MCP 重启后可用以下三个工具。无需在手机安装 BBchannel，不重载手机上的 MaaFGO。

1. 在数据目录新建 `bbc/`，放入国服 [BBchannel 配置](https://www.bilibili.com/opus/1165107327580241928)（单个 JSON 对象，最多 2 MB）。调用 `preview_bbc(filename="demo.json")`。只传文件名。复用本机 [MaaFGO](https://github.com/xlxyvergil/MaaFgo) 镜像的导入器和本地资料；缺导入器、不能唯一匹配、助战未指定具体从者、动态分支等可直接报错。
2. 核对 party、support、mystic_code、np_order（前 8 回合）与 bbc.wave_turns。**BBC 逐波动作会按固定回合展开**，早清或晚清都可能错位。预览展示最多 10 条警告，保存检查全部。仅好友、无固定攻击、礼装识别模板缺失、选卡条件损失、未知警告等均阻止保存。blockers 为空也不保证实战可用。
3. 用 `save_bbc(filename="demo.json", review_digest=上一步返回的完整摘要)` 保存；输入或转换结果变化需重新预览。同内容可重复调用，不覆盖不同内容。再用 `preview_battle(recipe=返回的recipe, count=1, formation="manual", equip=False)` 核对。自有礼装、技能强化和后排须另查；不要用 auto 期待空槽保留原从者。保存不创建战斗批次。首测限普通稳定周回，先核单场结算。
4. 所长接力独立使用 `relay_check(party_collection_nos=从者矩阵, equip_ids=礼装矩阵, check_inventory=True, remaining_turns=10, wave_turns=[1,2,2], boss_reserve=4)`。两个矩阵均为 10 队 × 3 位，从者用**图鉴编号**，礼装用**礼装 ID**，0 跳过；省略礼装矩阵则不检查礼装。冲突位置按 [队号, 位号] 从 1 开始。roster_ok 仅指编号格式与查重；inventory 返回最近有效扫描时间和未确认编号，未命中不能推断未持有。回合只填末波前各波剩余预计消耗，本例余 5 回合，裕度 1；负数表示达不到预留目标。不模拟停表、伤害、COST 或实机编队。

离线验证用合成两波配置，未覆盖真实玩家脚本的上机结算。后续可参考 [FGA 助战筛选](https://github.com/Fate-Grand-Automata/FGA/wiki/Support-Selection) 做次选白名单和失败原因统计，参考 [Chaldea 编队](https://docs.chaldea.center/zh/laplace/team) 核对强化与充能缺口。漏点重选沿用 [MaaFGO 原生实现](https://github.com/xlxyvergil/MaaFgo/pull/405)，不在外层重复点击。

## 满编羁绊作业（可选）

预览的 party_size 含助战，party 按 1～6 号位排列，empty_backline_slots 列出未指定的后排位置，backline_ce 按 4～6 号位列出主礼装。这里显示作业要求，不代表游戏现场。3/6 作业不会自动补齐后排，换用满编作业需另行预览。

- preset/archer_bond.json：自冠闪、借冠闪、圣诞阿蒂拉，后排伊什塔尔、克洛伊、威廉·退尔。确认自闪开局至少 70% NP、双方闪闪 S3 强化；助战筛选 50NP 冠位羁绊效果。
- preset/lancer_bond.json：妖兰、借冠位恩奇都、伊丽莎白，后排斯卡哈、迦尔纳、列奥尼达一世。仅Ⅰ～Ⅵ，确认妖兰一二再临、恩奇都 S3 强化、目标居中；未限定助战羁绊效果。

这两份作业均要求助战至少 100 级、宝二、技能 10/10/10，未限定黑杯，也不保证首回合双宝具。4～6 号位依次指定满破迦勒底午餐时光、名侦探芙尔摩斯、迦勒底午茶时光，自带满破合计羁绊 +20%。只有 auto 且 equip=True 才尝试装备，原生可能回退到非满破，请核对实际礼装。

不计助战，自有从者加三张后排礼装的 COST 为弓 63 + 36 = 99、枪 64 + 36 = 100。前排礼装另算，若另计 12 则分别为 111、112。出击前核对游戏显示的实际总额及上限。

## 其他专用作业（部分已实机验证，见下文）

- grand_assassin：1 借冠位王哈，2 自冠光狐，3 鬼一。grand_archer：自冠闪（开局至少 70% NP）、借冠位闪（锁追加二10）、圣诞南丁。grand_lancer：妖兰一二再临变身、借强化 S3 恩奇都、伊丽莎白，默认中间目标，仅Ⅰ～Ⅵ。三者筛选等级 115+、宝三以上、310、满破黑杯与 50NP 冠位羁绊；不保证 1T。助战不足须改作业重预览。
- unlock_archer 和 unlock_lancer：使用普通助战；优先手选起始 50NP 以上的闪闪或强化 S3 的恩奇都，模板仅限 90+、S3 10。弓为自万华镜闪 + 借闪 + 圣诞阿蒂拉（S1 满），第一回合自闪、第二回合借闪；枪为自黑杯妖兰一二再临 + 借恩奇都 + 伊丽莎白。需确认实际初始 NP、技能、目标和再临状态，不能照搬到钻研版。
- Windows 在仓库上级运行 .tc-env/Scripts/python.exe -X utf8 -B fgo-android-mcp/test_battle_bridge.py --replay。需要本机 Android 镜像、PC 库及 tc-*.png 私有样本。离线控制器拒绝点击、按键与滑动。默认不带 --replay 仅执行不依赖手机资源的单元测试。

## 实机修订
- 杀钻研：原王哈条件未命中时，用 grand_assassin_shiki（鬼一在第一位、借两仪式、光狐）。确认阶数和库存后推进。好友池会影响命中。
- 弓解放：优先 unlock_archer_full。首回合敌方满充能，先保护借闪，后排伊什塔尔、克洛伊、崔斯坦提供续战。检查攻略提示和自动编队弹窗，选中支援后先关闭再运行。宝具选卡取决于实际充能。
- 令咒不足时的两按钮续关页也拒绝输入。掉落、续关、资源确认与加载中都不能作为原生作业的直接入口。
