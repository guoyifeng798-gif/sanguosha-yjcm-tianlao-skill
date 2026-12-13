# -*- coding: utf-8 -*-
"""天牢判据引擎（纯计算，不碰游戏）。

输入：永久将名单（含当前是否已禁）、禁不掉名单、官阶档、天牢上限。
输出：一条「开着价值从高到低」的总排序；取前 K 个开着，其余禁。K = 永久将数 − 天牢上限。

两个官阶档完全分开（2026-12-12 用户要求）：
  普通档 normal（校尉 … 骠骑将军）：名单 roster.json，T1 = UP 每段推荐前 N + user_keep
  大将军档 big（大将军、大司马）：名单 roster_big.json，T1 = 12 将（缺的按替补链补）+ 它自己的 user_keep
  两档各读各的陷阱/炸框名单；官阶由游戏的天牢上限自动判定（detect_rank）

分档（已获用户批准，2026-12-12）：
  T0 禁不掉（官阶不够）——必然开着，直接占 K
  T1 有效将：见上；剔除陷阱/8分/无数据
  T2 压分位：≤4000 低分 + 炸框白名单。名额不够时分数偏高的先禁
  T3 陪跑：只从 ≤5500 里挑，先分数低、再强势位高
  T4 其余：按 期望伤害 = 权重 × 强势位亏损 从小到大
  T5 垃圾：8分 / 陷阱 / 无数据，最先禁

强势位超额：地主、农民分开算，C 表向 A 表收缩
  估计 = (C场次×C超额 + 1000×A超额) / (C场次 + 1000)；C场次<100 只用 A，标「低可信」
  一个将的价值 = max(地主, 农民)
非大将军：有效将里「农民位为正」的权重须 ≥ 一半；不满足时陪跑价值加弱势位惩罚
  价值 = 强势位 + 0.3 × min(0, 弱势位)
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")

C_MIN = 100          # C 表单位置场次门槛
SHRINK = 1000        # 向 A 表收缩的先验场次
LOW_SCORE = 4000     # 低分压分位
T3_MAX_SCORE = 5500  # 陪跑只从 5.5 分段及以下挑
WEAK_PENALTY = 0.3
MIN_VALID_WEIGHT = 120   # UP：有效将至少约 120 权重

# 游戏公示：官阶 → 天牢可禁数。大将军/大司马不限数，只限「最少开 N 个」
NORMAL_RANKS = {10: "校尉", 20: "郎将", 40: "偏将军", 100: "将军", 120: "上将军", 140: "国护军",
                200: "国都护", 260: "卫将军", 300: "车骑将军", 340: "骠骑将军"}
MAX_NORMAL_BAN = 340
BIG_MIN_OPEN = {"大将军": 80, "大司马": 60}

DEFAULT_PROFILE = {
    "scheme": 2003,
    "protect_schemes": [2002],
    "rank": "auto",
    "offline_ban_total": 340,
    "note": "scheme=只允许改的方案; protect_schemes=绝不碰的方案; rank=auto(按游戏天牢上限自动判)|normal(普通官阶)|big(大将军/大司马)",
}
# 实测「点了 banLen 不涨」的将，按天牢上限(≈官阶)分组；运行中新发现的会自动追加
DEFAULT_UNBANNABLE = {
    "340": ["刘备", "关羽", "赵云", "马超", "界孙权", "界甘宁", "黄盖", "界孙尚香", "曹操",
            "张辽", "吕布", "黄忠", "曹仁", "周泰", "夏侯惇", "界司马懿", "界郭嘉"],
}


def load(name, default=None):
    p = os.path.join(DATA, name)
    if not os.path.exists(p):
        return default
    return json.load(open(p, encoding="utf-8"))


def save(name, obj):
    json.dump(obj, open(os.path.join(DATA, name), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def profile():
    p = load("profile.json")
    if p is None:
        p = dict(DEFAULT_PROFILE)
        save("profile.json", p)
    return p


def known_unbannable(ban_total):
    u = load("unbannable.json")
    if u is None:
        u = DEFAULT_UNBANNABLE
        save("unbannable.json", u)
    return list(u.get(str(ban_total)) or [])


def add_unbannable(ban_total, names):
    u = load("unbannable.json") or dict(DEFAULT_UNBANNABLE)
    cur = u.setdefault(str(ban_total), [])
    for n in names:
        if n not in cur:
            cur.append(n)
    save("unbannable.json", u)


E = load("edges.json", {})
R = load("roster.json", {})              # 普通档
TRAP = set(R.get("trap_names") or [])
ZK = set((R.get("zhakuang") or {}).get("names") or [])
RB = load("roster_big.json", {}) or {}  # 大将军档
TRAP_BIG = set(RB.get("trap_names") or [])
ZK_BIG = set((RB.get("zhakuang") or {}).get("names") or [])


# ---------------- 官阶 ----------------
def detect_rank(ban_total, perm_n, n_vo_block):
    """按游戏读到的天牢上限判官阶。返回 (档 normal|big, 官阶名, 警告[])"""
    warn = []
    if ban_total in NORMAL_RANKS:
        return "normal", NORMAL_RANKS[ban_total], warn
    if isinstance(ban_total, int) and 0 < ban_total <= MAX_NORMAL_BAN:
        warn.append("天牢上限 %d 不在官阶表里（游戏可能改了），按普通档处理" % ban_total)
        return "normal", "未知官阶(上限%d)" % ban_total, warn
    title = "大将军"
    if isinstance(ban_total, int) and 0 < ban_total < perm_n:
        if perm_n - ban_total <= 70:      # 最少开 60 = 大司马，80 = 大将军
            title = "大司马"
    else:
        warn.append("天牢上限读到 %r，按大将军「最少开 80 个」估算" % (ban_total,))
    if n_vo_block:
        warn.append("判定为%s，但游戏仍说有 %d 个将官阶不够禁不掉，请核对" % (title, n_vo_block))
    return "big", title, warn


def effective_ban_total(rank, title, ban_total, perm_n):
    """实际用来算 K 的天牢上限。普通档 = 游戏值；大将军档游戏值不合理时按「最少开 N」估算。
    返回 (上限, 说明|None)"""
    if rank != "big":
        return ban_total, None
    if isinstance(ban_total, int) and MAX_NORMAL_BAN < ban_total < perm_n:
        return ban_total, None
    m = BIG_MIN_OPEN.get(title, 80)
    n = max(0, perm_n - m)
    if ban_total in NORMAL_RANKS:
        return n, "模拟：号是普通官阶，按%s最少开 %d 个估算天牢上限 %d" % (title, m, n)
    return n, "游戏天牢上限读到 %r，按最少开 %d 个估算为 %d" % (ban_total, m, n)


# ---------------- 单将画像 ----------------
def seg_of(score):
    if score is None: return "?"
    if score <= 4000: return "≤4000"
    if score >= 9000: return "9"
    if score >= 8500: return "8.5"
    if score >= 8000: return "8"
    for s in (7500, 7000, 6500, 6000, 5500, 5000):
        if score >= s: return str(s // 1000) + ("." + str(s % 1000 // 100) if s % 1000 else "")
    return "5"   # 4500 归入 5 分档（UP 口径）


def pos(d, side):
    """单个位置的超额估计。返回 (估计值|None, 低可信, C场次)"""
    a = (d.get("A") or {}).get("edge_%s_wr" % side)
    ct = d.get("C") or {}
    c = ct.get("edge_%s_wr" % side)
    cn = ct.get("%s_n" % side) or 0
    if c is not None and cn >= C_MIN:
        if a is None:
            return c, False, cn
        return (cn * c + SHRINK * a) / (cn + SHRINK), False, cn
    return a, True, cn


def prof(name, trap=None):
    """单将画像；edges 里没有返回 None。trap=陷阱名单（默认普通档的）"""
    d = E.get(name)
    if not d or "A" not in d:
        return None
    a = d["A"]
    lord, ll, lcn = pos(d, "lord")
    farm, fl, fcn = pos(d, "farm")
    vals = [x for x in (lord, farm) if x is not None]
    return {
        "name": name, "score": a.get("score"), "weight": a.get("weight") or 0,
        "lord": lord, "farm": farm,
        "strong": max(vals) if vals else None, "weak": min(vals) if vals else None,
        "low_conf": ll or fl, "lord_cn": lcn, "farm_cn": fcn, "An": a.get("tot_n") or 0,
        "seg": seg_of(a.get("score")), "trap": name in (TRAP if trap is None else trap), "esc": a.get("esc_rate"),
    }


def value(v, penalty):
    s = v["strong"]
    if penalty and v["weak"] is not None:
        s += WEAK_PENALTY * min(0.0, v["weak"])
    return s


# ---------------- T1 名单 ----------------
def t1_names(rank="normal"):
    """普通档 T1：UP 每段推荐前 N + user_keep（只读 roster.json）"""
    out = []
    for t in R.get("tiers") or []:
        if t.get("key") == "炸框":
            continue
        out += t["names"][:t["recommend_n"]]
    out += R.get("user_keep") or []
    seen, res = set(), []
    for n in out:
        if n not in seen:
            seen.add(n); res.append(n)
    return res


def resolve_big(perm_names, exp_names, trap=None):
    """大将军档 T1：12 将逐个落位，缺的按替补链补（只读 roster_big.json）。
    号上有（永久或体验）就开原将；没有就按 subs 找第一个号上有、没用过、能用的；再走 fallback；都没有就空着。
    返回 (T1 名单, 落位表[{core, seg, use, how}])"""
    trap = TRAP_BIG if trap is None else trap
    perm_names, exp_names = set(perm_names), set(exp_names)
    have = perm_names | exp_names

    def usable(n):
        v = prof(n, trap)
        return n in have and v is not None and v["strong"] is not None and not v["trap"] and v["seg"] != "8"

    def src(n):
        return "永久" if n in perm_names else "体验"

    used, slots = set(), []
    cores = RB.get("core") or []
    core_names = set(c["name"] for c in cores)
    for c in cores:                                   # 先让原将占位，免得被别的位置当替补抢走
        if usable(c["name"]):
            used.add(c["name"])
    for c in cores:
        n = c["name"]
        if n in used and usable(n):
            slots.append({"core": n, "seg": c.get("seg"), "use": n, "how": "原将(%s)" % src(n)})
            continue
        pick, how = None, None
        for s in c.get("subs") or []:
            if s not in used and s not in core_names and usable(s):
                pick, how = s, "替补"; break
        if pick is None:
            for s in RB.get("fallback") or []:
                if s not in used and s not in core_names and usable(s):
                    pick, how = s, "跨段替补"; break
        if pick:
            used.add(pick)
            slots.append({"core": n, "seg": c.get("seg"), "use": pick, "how": "%s(%s)" % (how, src(pick))})
        else:
            slots.append({"core": n, "seg": c.get("seg"), "use": None, "how": "空着"})
    out = [s["use"] for s in slots if s["use"]] + list(RB.get("user_keep") or [])
    seen, res = set(), []
    for n in out:
        if n not in seen:
            seen.add(n); res.append(n)
    return res, slots


# ---------------- 排序 ----------------
def build_plan(perm, unbannable, rank, ban_total, exp_names=()):
    """perm: [{full, banned}]（永久将，按武将名去重）
    返回 dict：order(开着价值从高到low)、K、target_open、unban、ban、统计与警告"""
    if rank == "big":
        trap, zk = TRAP_BIG, ZK_BIG
        t1_list, slots = resolve_big([g["full"] for g in perm], exp_names, trap)
    else:
        trap, zk = TRAP, ZK
        t1_list, slots = t1_names(), None
    t1_idx = {n: i for i, n in enumerate(t1_list)}
    P = lambda n: prof(n, trap)
    rows = []
    for g in perm:
        nm = g["full"]
        v = P(nm)
        nodata = v is None or v["strong"] is None
        if nm in unbannable:
            tier = 0
        elif nm in t1_idx and not nodata and not v["trap"] and v["seg"] != "8":
            tier = 1
        elif nm in zk or (v and v["score"] is not None and v["score"] <= LOW_SCORE and not v["trap"]):
            tier = 2
        elif nodata or v["trap"] or v["seg"] == "8":
            tier = 5
        elif v["score"] <= T3_MAX_SCORE:
            tier = 3
        else:
            tier = 4
        rows.append({"full": nm, "banned": bool(g["banned"]), "v": v, "tier": tier, "nodata": nodata,
                     "valid": nm in t1_idx and not nodata and not (v and (v["trap"] or v["seg"] == "8"))})

    # 有效将 = T1 + 禁不掉里属于推荐名单的 + 名单里的体验将（都会开着）
    valid = [r["v"] for r in rows if r["valid"] and r["tier"] in (0, 1)]
    valid += [P(n) for n in exp_names if n in t1_idx and P(n) and P(n)["strong"] is not None]
    tw = sum(v["weight"] for v in valid)
    fw = sum(v["weight"] for v in valid if (v["farm"] or 0) > 0)
    farm_ok = rank == "big" or tw == 0 or fw >= 0.5 * tw
    penalty = not farm_ok

    for r in rows:
        v = r["v"]
        r["val"] = value(v, penalty) if not r["nodata"] else None
        r["dmg"] = v["weight"] * max(0.0, -r["val"]) if r["val"] is not None else None

    def key(r):
        t, v = r["tier"], r["v"]
        if t == 0: return (0, 0, 0, 0)
        if t == 1: return (1, t1_idx[r["full"]], 0, 0)
        if t == 2: return (2, 0 if r["full"] in zk else 1, v["score"] if v else 0, v["weight"] if v else 0)
        if t == 3: return (3, v["score"], -r["val"], 0)
        if t == 4: return (4, r["dmg"], v["score"], -r["val"])
        cat = 2 if r["nodata"] else (1 if v["trap"] else 0)   # 越靠后越先禁
        return (5, cat, v["weight"] if v else 0, 0)

    order = sorted(rows, key=key)
    K = max(0, len(perm) - ban_total)
    target_open = set(r["full"] for r in order[:K])
    for r in order:
        r["target_open"] = r["full"] in target_open
    unban = [r for r in order if r["target_open"] and r["banned"] and r["tier"] != 0]
    ban = [r for r in reversed(order) if not r["target_open"] and not r["banned"]]

    warn = []
    n01 = sum(1 for r in rows if r["tier"] in (0, 1))
    if n01 > K:
        warn.append("禁不掉 + 有效将 = %d > 必开数 K=%d：有效将尾部会被禁" % (n01, K))
    if tw < MIN_VALID_WEIGHT:
        warn.append("有效将总权重 %d < %d（UP 下限，约 15%%）：可能大量炸框" % (tw, MIN_VALID_WEIGHT))
    if slots:
        empty = [s["core"] for s in slots if not s["use"]]
        if empty:
            warn.append("12 将里这几个位置号上没有、替补也用完了，空着：" + "、".join(empty))
    perm_names = set(r["full"] for r in rows)
    missing = [n for n in t1_list if n not in perm_names]
    blocked = [r["full"] for r in rows if r["full"] in t1_idx and r["tier"] not in (0, 1)]
    return {"order": order, "K": K, "ban_total": ban_total, "rank": rank, "unban": unban, "ban": ban,
            "tw": tw, "fw": fw, "farm_ok": farm_ok, "penalty": penalty, "warn": warn,
            "t1_missing": missing, "t1_blocked": blocked, "perm_n": len(perm), "slots": slots}
