# 工作交接：yjcm-tianlao（天牢自动禁将，全官阶）

更新：2026-12-12（本次接手者重写，旧版内容已作废）

## 现状一句话

Skill 已可直接交给 AI 使用：唯一入口 `scripts/tianlao.py`，流程 plan → 用户确认 → run --yes → 自动 verify。今天已在实盘跑过一次，核验全部通过。

## 怎么接着用

照 `SKILL.md` 做。要点：

1. Python 用 `& "$env:USERPROFILE\.local\bin\uv.exe" run --no-project --with websocket-client python`（PATH 上的 python 是 WindowsApps 占位符；uv 自动装 websocket-client）；PowerShell 先设 `$env:PYTHONIOENCODING='utf-8'`；在 `scripts/` 下跑。
2. 读游戏前请用户**手动**打开「斗地主 → 禁将」并切到方案 2003（WeGame 管理员权限，UIPI 拦自动操作）。
3. `python tianlao.py plan` → 把三份清单给用户看 → 用户确认后 `python tianlao.py run --yes` → 把核验结果原样汇报。
4. 方案 2002「特色框」是用户自己调的，绝对不碰。

## 账号事实（2026-12-12 实时读取）

- 官阶：骠骑将军，`banTotal` = 340。
- 永久将 533，体验将 145（禁不掉，不占 K）。必开数 K = 533 − 340 = 193。
- 游戏 VO 判定禁不掉 34 个，全部需大将军：刘备、关羽、界张飞、诸葛亮、赵云、马超、黄月英、界孙权、界甘宁、吕蒙、黄盖、界周瑜、界大乔、界陆逊、界孙尚香、曹操、界司马懿、夏侯惇、张辽、许褚、界郭嘉、界甄姬、界华佗、吕布、貂蝉、华雄、黄忠、魏延、夏侯渊、曹仁、小乔、周泰、张角、于吉。

## 今天实盘执行结果

> ⚠ 以下是 2026-12-12 这个号的历史记录，只用来对比、发现异常，**不能照搬执行**。每次都要连游戏重新 plan、自己判断（见 `SKILL.md`「每次都要重新判断，不能照搬旧表」）。

- 构成：T0 禁不掉 34、T1 有效将 18、T2 压分位 121、T3 陪跑 20（4100–4200 分）。有效将权重 274，其中农民位为正 193，达标（≥一半）。
- T1 18 个：鲍三娘、威张星彩、威马腾、谋关羽、威董卓、李昭仪、谋程昱、荀勖、神张角、威曹彰、谋马谡、徐妏、谋张任、神刘备、牛辅、裴秀、桓阶、史阿。
- 解禁 18 个（全部 ok）：皇甫嵩、界马岱、董允、张勋、乐就、刘宏、刘琦、辛宪英、司马徽、严颜、管辂、界关平、鲁肃、张闿、祝融、乐綝、段巧笑、曹性。
- 新禁 18 个（全部 ok）：李异谢旌、吕玲绮、冯方、庞德公、杜夔、界钟会、界SP黄月英、傅肜傅佥、李傕、是仪、界顾雍、界孙休、界杜畿、朱灵、界李儒、界曹休、界曹冲、马日磾。
- 第 2 轮「已是最优，无需改动」；核验「✔ 全部通过」；仍 340/340，只改了 2003。
- 轲比能、邢道荣继续禁着（被用户追加的桓阶、史阿挤出）。

## 用户拍板过的事

- 整套 T0–T5 排序方案：用户原话「全都按照你的来」。
- `roster.json` 的 `user_keep`（固定必开）：谋张任、神刘备、牛辅、裴秀、桓阶、史阿（后两个是今天追加的）。
- 6 分段推荐前 N：非大将军 2 / 大将军 4。

## 2026-12-12 下午：全官阶 + 大将军 12 将（已实装，只做了离线回归）

用户拍板：
- 「全官阶通用，但其他官阶要和大将军及以上完全区分开」→ 普通档只读 `roster.json`，大将军档只读 `roster_big.json`（含各自的陷阱/炸框名单）。
- 官阶表：校尉 10、郎将 20、偏将军 40、将军 100、上将军 120、国护军 140、国都护 200、卫将军 260、车骑将军 300、骠骑将军 340；大将军不限、最少开 80；大司马不限、最少开 60。
- 大将军 12 将 = `{威董卓, 威马腾, 威关银屏, 谋诸葛亮, 威张星彩, 谋关羽, 李昭仪, 谋程昱, SP祝融, 谋沮授, 谋周瑜, 鲍三娘}`。「鲍三娘是新更新的，有就开」；号上缺的「全部按照替补补上」，不设上限；替补表按我给的默认接受。

改动：
- `engine.py`：加 `NORMAL_RANKS`、`BIG_MIN_OPEN`、`detect_rank`、`effective_ban_total`、`resolve_big`（12 将落位 + 替补链）；`build_plan` 按档选名单，返回 `slots`。旧版备份 `_engine_old.py`。
- `tianlao.py`：`make_plan(st, want, strict)` 自动判档；指定档与判定不一致时 plan 当模拟、run 中止；大将军档上限是估算时 run 中止；报告加「12 将落位」。旧版备份 `_tianlao_old.py`。
- `roster_big.json`：加 `trap_names`（19）、`zhakuang`（12）、`meta.trap_zk_note`。
- `profile.json`：`rank` 改为 `auto`。

回归（全部只读，没连游戏）：
- 普通档 × `live.json`（实盘后）：新旧版都是解禁 0、禁 0，核验通过，排序和开/禁目标完全一致。
- 普通档 × `live_dump.json`（实盘前）：新旧版都是解禁 19、禁 19，一致。
- 大将军档模拟：K=80；开着 = T1 7 个（威董卓、威马腾、威张星彩、谋关羽、李昭仪、谋程昱、鲍三娘）+ T2 73 个；5 个体验将（威关银屏、谋诸葛亮、SP祝融、谋沮授、谋周瑜）本来开着、不占 K；禁 113。警告：上限为估算；有效将权重 108 < 120。
- 替补链（假设号上没有威董卓、威马腾、李昭仪、谋程昱、谋诸葛亮、鲍三娘）：威董卓→荀勖、威马腾→武陆抗(体验)、谋诸葛亮→神张角、李昭仪→谋蒋济(体验)、谋程昱→裴秀、鲍三娘→神刘备。
- 低官阶（校尉 10、国护军 140）：K 计算正常。
- strict：普通号指定 `big` 去 run → 中止。

## 待决事项

1. ~~大将军档 `user_keep` 是否沿用普通档那 6 个~~ → 已定（2026-12-12）：不沿用。用户原话「大将军按照我上面发的数据来执行，没有对应就开替补的，普通的这几个大将军没必要必开」。`roster_big.json` 的 `user_keep` 保持空。
2. 大将军档待实测项见 `SKILL.md`「大将军档待实测」：游戏读到的 `banTotal`、体验将算不算进 80/60、大司马识别规则。
3. 号上缺的推荐将（普通档）：plan 报告会列出来，按 UP 规则不顺延，只提示。

## 已知的坑（都已修，别再踩）

- `FightLandlordConfiger` 等是模块局部变量，`window` 上没有 → 用 `cdp.call_with_scope` 从 `onItemClick` 的 `[[Scopes]]` 取。上一任的 probe_canban 就死在这里，所以当时没有 canban 数据，「禁不掉 17 个」是手工猜的。
- `VO.EnableForbidden` 是数字 1 → 按真假值判断。
- 旧 `JS_DUMP` 的 `g.CanBan` 读错对象 → 只用 `apply.dump2()`（旧 `JS_DUMP` 已删）。
- 已禁判断要同时看 id 和 BaseGeneralID（只查 id 漏约 42 个）。
- 鼠标坐标自动化无效，只能走游戏内部逻辑。

## 文件状态

- 在用：`scripts/tianlao.py`、`engine.py`、`apply.py`（只用 dump2/toggle3/query/status）、`cdp.py`、`plan.py`。
- 2026-12-12 晚精简：已删 `scripts/legacy/`（旧脚本和探针）、`scripts/__pycache__/`、`references/history_notes.md`，以及 `apply.py` 里会绕过安全规矩直接改游戏的旧接口（`ban/unban`、`dump`、`verify`、`click_toggle`、`apply_list`、`toggle2`、`JS_DUMP` 等），命令行只留只读的 `status` / `query` / `canban`。两档 `plan --offline` 输出与精简前逐字一致。删前整套备份：`$env:USERPROFILE\yjcm-tianlao_备份_20261212`。
- 数据：`profile.json`、`roster.json`、`edges.json`、`unbannable.json`、`live.json`（今天最新 dump）、`live_dump.json` + `scheme_ids.json`（只给 `--offline`）。
- `data/` 下的旧流程产物（`fill340_to_ban*.txt`、`ideal_to_*.txt`、`pool.json`、`ban_ids.json`、`roster.json.bak`、`开出来的武将清单.xlsx`）已删；`backend.xlsx`、`winrate.xlsx` 是 `edges.json` 的上游源，保留。

## 失效条件（汇报时要提）

- 官阶变化：`banTotal`、K、禁不掉名单都会变，重新 plan 即可，代码不用改；升大将军/大司马会自动切到大将军档（`rank=auto`），第一次请先只跑 plan，核对「大将军档待实测」那几项。
- 旧版 `_engine_old.py`、`_tianlao_old.py` 暂时保留，作回归对照；大将军档实测通过后可以删。
- 版本更新 / UP 名单更新：要换 `edges.json`、`roster.json`。
- 游戏前端改版：`AutoPrisonFightLordPoolWindow`、`onItemClick` 闭包结构变了，`dump2` 会报「scope 里找不到」，需要重新探。
