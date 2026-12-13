# CDP 执行协议与踩坑记录

> ⚠ 2026-12-12 更新：现行流程只走 `scripts/tianlao.py`（见 SKILL.md）。本文第 4、12 条和末尾「标准操作流程」「账号事实（12-11）」「实战记录」是上一任的旧做法，已作废，仅作历史参考。最新、最关键的是第 21、22 条。

## 连接方式

游戏进程 `Sgsc10th.exe` 监听 `127.0.0.1:9222`（CEF 调试端口）。
`scripts/cdp.py` 是轻量客户端：拉 `/json/list` 找 page target，用 `websocket-client` 连上，发 `Runtime.evaluate`。

```python
ws = websocket.create_connection(ws_url, timeout=15)
msg = {"id":1, "method":"Runtime.evaluate",
       "params":{"expression":js, "returnByValue":True, "awaitPromise":True, "userGesture":True}}
```

前置：游戏必须**打开天牢/永久将禁将面板**，否则 `walk(Laya.stage)` 找不到 `AutoPrisonFightLordPoolWindow`，JS 返回 `{err:'no window'}`。

## Laya 对象结构（2026年12月版）

- 目标窗口：`AutoPrisonFightLordPoolWindow`（遍历 `Laya.stage._children` 递归找）
- 搜索框：`w.searchView.text = KEY; w.updatePanel()`
- 结果列表：`w.panel.DataProvider`（每项含 `id / generalName / GeneralFullNameText / searchkey / generalItemId / BaseGeneralID / IsForeverSelf`）
- 点击单元格：`w.panel.event('ITEM_CLICK',[ui.RendererIndex, ui.RendererData, ui])`，其中 `ui` 来自 `w.panel.itemUIDic`
- 禁/解禁是同一个事件（已禁再点=解禁），内部走 `CReqAutoPrisonGeneralForbidden(curConfigID, generalItemId, bool)`
- 状态：`w.banGeneralIDs`（数组）、`w.banTotal`（上限340）、`w.banCurCnt.text`
- 全部将：`w.getAllGeneralInfos(w.modeID)`
- 舞台 1600×900，canvas 有缩放偏移（约0.6667+偏移10,0）

## 已固化的坑（别再踩）

1. **鼠标坐标自动化全部无效**：`SetCursorPos`/`SendInput`/`mouse_event`/`PostMessage` 都失败，鼠标钉在(775,427)。唯一可行是 CDP 调游戏内部逻辑。
2. **名字匹配**：搜索框用基础名（去 `界/神/威/谋/星/乐/武/SP/冥` 等前缀），但结果要按 `full == 目标全名` 精确匹配，否则"界X"会匹配错。踩过的坑：把"吴懿"的"吴"当国家前缀去掉 → 已修正（`core_name` 只去真前缀，不动单字国名）。
3. **% 格式化坑**：JS 模板里不要混用 `%s` 占位符和 `%` 格式化——之前 `cdpban.py` 因 `%` 格式化报错。本 skill 统一用 `__ARG__` / `__WALK__` token 替换。
4. **非永久将禁不掉**：`IsForeverSelf != true` 的体验将禁不了，看 `dump2` 输出（`data/live.json`）的 `forever` 字段。
5. **标准包将只有大将军/大司马才能禁**（用户2026-12-11权威补充）：这是官阶门槛，不是 bug。标准包/界标包老将（刘备、关羽、张飞、诸葛亮、貂蝉、吕蒙、许褚、华雄、夏侯渊、界张飞、界夏侯氏、界吴国太、界郭图逢纪、界刘表、甘夫人、何太后、界马忠、界步练师、纪灵等）在骠骑将军及以下**点了没反应，禁不掉**。本号官阶37骠骑将军 → 这批将全部跳过。只有升到大将军/大司马才能禁它们。禁满时这是硬约束，别浪费名额反复尝试。
6. **环境变量污染**：沙箱注入 `ELECTRON_RUN_AS_NODE=1` 会让 Electron 程序秒退（假阴性），测 GUI 前要净化 env。本工具走 CDP 不受影响。
7. **一次禁太多会卡**：每步 `time.sleep(0.32)` 等状态刷新，按 `status` 确认生效再继续。
8. **JS_CLICK 的 ID 必须是裸数字**：`var ID=2204`（数字），不能是 `var ID="2204"`（字符串），否则 `d.id===ID`（数字 vs 字符串）恒为 false，报 `renderer not found`。`apply.py` 的 `ev()` 已处理：纯数字串不转义、搜索词用 json.dumps 加引号。
9. **verify 的"有效将Top49"是假阳性**：它按"总胜率×权重"排序，正是 skill 批判的"总胜率被地主占比污染"。报"误禁有效将"时不要照它解禁——要先用 `plan.py info` + `dual_positive()` 看 C 表两个位置是否真不亏。实测神庞统/曹芳/谋董承等 C 表地主位亏 -11~-42pp，根本不该解禁。
10. **banIds 里的 id = resolve 的搜索 id，不是 base id**：搜索结果里 `id`(如界夏侯氏935) 和 `BaseGeneralID`(336) 是两套。禁成功后 banIds 加的是搜索 id(935)。`click_toggle` 曾同时检查 `bid in now`，导致 base≠item 的将点成功后误判"未生效"，下一轮又点 → toggle 把已禁的解禁，状态来回横跳。**验证只认 `tid in now`（搜索id）**。
11. **必须先搜索再点击**：直接拿 `getAllGeneralInfos`(dump) 的将调 `JS_CLICK` 全部失效——因为 cell 没渲染，`itemUIDic` 里没有 renderer。必须走 `resolve()`（先 `searchView.text=KEY; updatePanel()`）让 cell 出现再点。`fill_to_max.py` 因此走 resolve 路径。
12. **dump 的 `canban` 字段不可靠**：实测所有将读出来 `canban=False`，不能拿它筛"可禁"。禁不掉只能靠"点击后 banLen 不涨"来识别并跳过。`forever` 字段可靠。
13. **脚本内部计数会虚高**：批量禁将时脚本用本地 `already` 集合计数，因刷新延迟可能比真实 banLen 高几。**以 `status` 的 banLen 字段为唯一权威**，每步重读确认（fill_to_max.py 已这样做）。
14. 🔴 **禁满必须权重优先，别先禁低分填充**：判据第一条"禁将收益来自权重"。权10将被发到概率最高，权4的4000分填充基本抽不到。正确顺序：权10极亏→陷阱/8分→权8/7/6偏科→最后才是低分填充。踩坑：初版按"4000极亏优先"把42个权4填充禁了、留35个权10极亏，低分占比跌到43%（目标80%）。修正后57.7%。
15. **解禁分支别引用 bid**：`click_toggle` 解禁成功条件是 `tid not in now`（搜索id口径）；曾误用了已删除的 `bid` 变量报 NameError。

16. 🔴 **判断"禁没禁"只能看 UI 的 `ui.Selected`**（2026-12-12 实测）：`banIds` 里存的 id、`dump` 的 `id`、`resolve` 的 `tid` 是**三套不同体系**，同名武将还可能有多个 id。用 id 比对永远对不齐，会出现"明明禁上了却说没禁""以为没禁实际已禁"。唯一可靠办法：搜索该将 → 取 cell → 读 `ui.Selected`（true=已禁）。`apply.py query <名字>` 就是这个。

17. 🔴 **搜索后必须等一帧渲染再点击**：`w.searchView.text=KEY; w.updatePanel()` 之后立刻取 `itemUIDic`/`Selected` 拿到的是**旧数据**，点击会按错的 `Selected` 算出反方向（把已禁的解禁）。正确做法把整段包成 `Promise` + `setTimeout(220ms)`，靠 CDP 的 `awaitPromise:true` 等渲染完再取 cell、再点。`apply.py toggle3()` 已内置；实测田丰/马腾从"方向异常"变成稳定 +1。

18. 🔴 **`onItemClick` 源码就是禁将规则书**（`String(w.onItemClick)` 可直接读）。想禁一个将（`s=!Selected`）时依次拦截：
    - `!限免 && !IsSelfGeneral` → 提示 TIP_8
    - `!a.EnableForbidden || !t.IsForeverSelf` → 提示 TIP_2（**体验将永远禁不掉**，IsForeverSelf=false）
    - `!a.CanBan` → 提示 TIP_5 + `a.GetOfficialRankName()`（**官阶不够，这才是标准包/界标包禁不掉的真正原因**）
    - `banGeneralIDs.length >= banTotal` → 提示 TIP_3（名额满）
    全部通过才调 `AutoPrisonGeneralManager.CReqAutoPrisonGeneralForbidden(curConfigID, t.generalItemId, s)`。
    ⇒ 推论：**体验将不占"可禁名额"，禁它纯属浪费时间**；骠骑将军号上黄忠/孔融/诸葛京/夏侯恩/星蒋琬/韩龙等权10极亏将就是 CanBan=false，禁不掉，不用反复试。

19. 🔴 **名额分配按「期望伤害 = 权重 × 亏损」**：权4将即使亏 40pp，被发到的概率也只有权10的 2/5，`4×40=160` 低于 `10×26=260`。所以补满名额时**不能"谁刚解禁就禁回去"**（会把权10不亏的傅肜傅佥 +0.98pp 又填回去），要按 `weight × (-最弱pp)` 排序取最高者。权10但位置不亏（傅肜傅佥/庞德公/吕玲绮/杜夔/李异谢旌）留在池子里是**无害占位**，比禁掉更优。


## 实战记录（2026-12-11）
按 skill 判据给某号调整天牢：当前292 → 解禁6个UP推荐/低分(神张角/鲍三娘/SP马超/董承/荀勖/威董卓) + 新禁12个陷阱/8分(张琪瑛/刘巴/乐大乔/凌操/威孙权/乐蔡邕/钟毓/马邈/威孙策/阎象/张裕/谋徐盛) = 最终298/340。
核验：低分135全保留、UP推荐23全保留、陷阱13全禁。
教训：禁将收益来自权重——权重4的将抽不到，别浪费名额；真正要禁的是高权重偏科将。不要把当前已禁的131个"权重低/位置不亏"将大面积解禁，那是推翻用户既有配置。

### 禁满模式（2026-12-11）
用户要求"多出来的4000分和垃圾也禁掉，禁满，禁完后胜率最高"。

**🔴 第一版犯了大错（配额花反）**：`fill_to_max.py` 初版按"陷阱→8分→4000极亏→偏科"排序，把42个权4低分填充禁了，却留了35个权10极亏的在池子里（谋黄权-52pp/柏灵筠-37pp/谋吴懿-30pp…）。后果：保留池>4000占55%、低分只43%，与"80%低分填充"目标完全相反。根因：**忘了判据第一条——禁将收益来自权重**。

**修正**：`swap.py` 做1:1换（解禁34个权4填充→禁34个权10极亏），`try_bad.py` 清残留，`fixup.py` 补满。最终：
- 禁340/340，保留227(下限193+34余量)
- 低分≤4000占比 43%→**57.7%**
- 权10极亏大将清掉：苏飞/谋黄权/柏灵筠/谋吴懿/谋黄盖/谋杨奉/崔芷/谋程普/王越/谋许攸/神孙权/田丰/马腾/陈武董袭等
- UP核心/有效将0误禁、陷阱全禁
- 确实禁不掉（标准包/机制）：孔融/张任/曹洪/蒋琬费祎/黄忠
- **2026-12-12 追加实测禁不掉**：**界司马懿（A -14.60，7697 场）、界郭嘉（A -11.66，20589 场）**——点禁 banLen 不涨。界标包里凡 CanBan=false 的都在此列，别反复试。

**`fill_to_max.py` 已改为权重优先排序**：陷阱/8分 → 权10极亏 → 权8/7/6偏科；低分权4填充一律不主动禁。以后禁满直接跑它不会再花反配额。

另修正执行器bug(banIds用搜索id非base id、必须先搜索再点、canban字段不可靠、解禁分支bid未定义)，见坑#10~13。

## 标准操作流程（改天牢）

```
1. python tianlao.py plan          # 连游戏读将池（写 data/live.json），算出解禁/新禁清单
2. 把清单给用户看，等确认
3. python tianlao.py run --yes     # 先解禁后禁，逐个读 banLen 确认，跑完自动 verify
```
（旧流程的 `apply.py dump/ban/verify` 已删；`plan.py ban/pick` 只打印、不改游戏，但判据是旧的，不要拿来出清单。）

## 账号事实（2026-12-11 快照）

- 官阶37骠骑将军，禁将上限340
- 将池533永久将 + 145体验将
- 官阶37骠骑将军 → **标准包将禁不了**（需大将军/大司马）
- 规则：至少保留约193将，所以实际能禁的空间有限
- 实测最终状态（2026-12-11 禁满后）：**禁340/340**，保留217永久将；UP核心将23个/双位置正有效将9个全未禁；陷阱将13个全禁；约20个标准包老将因官阶禁不掉自动跳过

### 20. banIds 里存的是 BaseGeneralID 或 id —— 统计必须两个都查（2026-12-12）
游戏内部 `AutoPrisonGeneralManager.GetPlanDataByConfID(curConfigID).generalIDs` 是字典，
判"某将是否被禁"的逻辑是 `generalIDs[BaseGeneralID] || generalIDs[id]`。
`JS_STATUS` 读出来的 `banGeneralIDs` 数组里因此混杂着 base id 和 item id。
- 坑：只按 `x['id'] in banIds` 统计 → 有 **42 个将**被判成"开着"，实际是禁着的（它们是 base id 命中）
- 后果：以为池子里高分开着 99 个，实际只有 67 个；据此"再禁 41 个"全是无效操作，还把腾出来的名额浪费掉
- 正确写法：`def isb(x): return x['id'] in B or (x['base'] and x['base'] in B)`
- `AutoPrisonGeneralManager` **不是全局对象**（`ReferenceError: not defined`），只能通过
  `AutoPrisonGeneralManager.GetInstance()` 在窗口方法内部用；外部要读状态就靠 `JS_STATUS` 的数组 + base 兜底
- 幽灵 id（2054/290/336 等）不是无效占位，别去"清理"，它们就是同基础将的另一版本
- （2026-12-12 更正：外部也能拿到，见第 21 条。）

### 21. 🔴 模块局部类要从 `onItemClick` 的 `[[Scopes]]` 取（2026-12-12）
`FightLandlordConfiger`、`GameGeneralManager`、`AutoPrisonGeneralManager`、`GeneralConfiger` 都是打包模块里的局部变量，`window` 上没有，`Runtime.evaluate` 里直接写会 `ReferenceError: FightLandlordConfiger is not defined`（上一任的 probe_canban.py 就死在这，所以当年没拿到可禁数据，canban 只能靠猜）。
做法（已封装为 `cdp.call_with_scope(decl, names)`）：
1. `Runtime.evaluate` 找到窗口，返回 `w.onItemClick`（不 returnByValue），拿到函数的 objectId；
2. `Runtime.getProperties(objectId)` → `internalProperties` 里的 `[[Scopes]]`；
3. 遍历各 scope（目标在 scope 0，Closure）的属性，找到所需类名的 objectId；
4. `Runtime.callFunctionOn(objectId=函数, functionDeclaration=decl, arguments=[{objectId:类1},{objectId:类2}...], returnByValue=True, awaitPromise=True)`。
`decl` 写成 `function(FightLandlordConfiger, GameGeneralManager){ ... }`，函数体里自己 walk 找窗口。失败信息：`no window（禁将界面没开）`、`no [[Scopes]]`、`scope 里找不到: ...`、`cdp: ...`。
游戏前端改版后若报「scope 里找不到」，先 `String(w.onItemClick)` 看它现在引用了哪些名字。

### 22. 🔴 `VO.EnableForbidden` 是数字 1，不是 true（2026-12-12）
`CanBan` 是布尔，`EnableForbidden` 是 `1`/`false`。写 `a.EnableForbidden===true` 会把 533 个永久将全判成禁不掉。一律 `!!a.EnableForbidden`。
实测分布（骠骑将军，forever / CanBan / EnableForbidden / 已禁）：(T,true,1,T) 340、(T,true,1,F) 159、(F,true,1,F) 141、(T,false,1,F) 34、(F,false,false,F) 4。即可禁永久将 499 个，VO 判定禁不掉的永久将 34 个（全部需大将军）。
同时第 12 条「dump 的 canban 不可靠」的原因也查清了：旧 JS_DUMP 读的是 `g.CanBan`（武将信息对象），不是 VO；现在 `apply.dump2()` 读 VO，可靠。
`w.configer` 就是 GeneralConfiger 实例；`w.getAllGeneralInfos(e)` = `GameModeConfiger.GetInstance().GetModeGenerals(e, true)`；`w.modeID` = 36。
