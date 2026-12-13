# -*- coding: utf-8 -*-
"""天牢判据引擎（纯计算，不碰游戏）。

输入：永久将名单（含当前是否已禁）、禁不掉名单、官阶档、天牢上限。
输出：一条「开着价值从高到低」的总排序；取前 K 个开着，其余禁。K = 永久将数 − 天牢上限。

分档（已获用户批准，2026-12-12）：
  T0 禁不掉（官阶不够）——必然开着，直接占 K
  T1 有效将：UP 每段推荐前 N（6分段 非大将军2/大将军4）+ 用户拍板 user_keep；剔除陷阱/8分/无数据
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

DEFAULT_PROFILE = {
    "scheme": 2003,
    "protect_schemes": [2002],
    "rank": "normal",
    "offline_ban_total": 340,
    "note": "scheme=只允许改的方案; protect_schemes=绝不碰的方案; rank=normal(非大将军)|big(大将军/大司马)",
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
R = load("roster.json", {})
TRAP = set(R.get("trap_names") or [])
ZK = set((R.get("zhakuang") or {}).get("names") or [])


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


def prof(name):
    """单将画像；edges 里没有返回 None"""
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
        "seg": seg_of(a.get("score")), "trap": name in TRAP, "esc": a.get("esc_rate"),
    }


def value(v, penalty):
    s = v["strong"]
    if penalty and v["weak"] is not None:
        s += WEAK_PENALTY * min(0.0, v["weak"])
    return s


def t1_names(rank):
    out = []
    for t in R.get("tiers") or []:
        if t.get("key") == "炸框":
            continue
        n = t.get("recommend_n_big", t["recommend_n"]) if rank == "big" else t["recommend_n"]
        out += t["names"][:n]
    out += R.get("user_keep") or []
    seen, res = set(), []
    for n in out:
        if n not in seen:
            seen.add(n); res.append(n)
    return res


def build_plan(perm, unbannable, rank, ban_total, exp_names=()):
    """perm: [{full, banned}]（永久将，按武将名去重）
    返回 dict：order(开着价值从高到低)、K、target_open、unban、ban、统计与警告"""
    t1_list = t1_names(rank)
    t1_idx = {n: i for i, n in enumerate(t1_list)}
    rows = []
    for g in perm:
        nm = g["full"]
        v = prof(nm)
        nodata = v is None or v["strong"] is None
        if nm in unbannable:
            tier = 0
        elif nm in t1_idx and not nodata and not v["trap"] and v["seg"] != "8":
            tier = 1
        elif nm in ZK or (v and v["score"] is not None and v["score"] <= LOW_SCORE and not v["trap"]):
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
    valid += [prof(n) for n in exp_names if n in t1_idx and prof(n) and prof(n)["strong"] is not None]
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
        if t == 2: return (2, 0 if r["full"] in ZK else 1, v["score"] if v else 0, v["weight"] if v else 0)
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
    perm_names = set(r["full"] for r in rows)
    missing = [n for n in t1_list if n not in perm_names]
    blocked = [r["full"] for r in rows if r["full"] in t1_idx and r["tier"] not in (0, 1)]
    return {"order": order, "K": K, "ban_total": ban_total, "rank": rank, "unban": unban, "ban": ban,
            "tw": tw, "fw": fw, "farm_ok": farm_ok, "penalty": penalty, "warn": warn,
            "t1_missing": missing, "t1_blocked": blocked, "perm_n": len(perm)}
