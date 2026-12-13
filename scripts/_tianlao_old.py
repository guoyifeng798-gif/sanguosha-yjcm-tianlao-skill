# -*- coding: utf-8 -*-
"""天牢自动禁将 —— 唯一入口（全官阶）。

  python tianlao.py plan [--offline] [--rank normal|big] [-v]   # 只读演练：三份清单，不碰游戏状态
  python tianlao.py run  --yes [--rank ...]                     # 执行：先解禁后禁，逐个 toggle3，完了自动 verify
  python tianlao.py verify [--offline]                          # 只读核验
  python tianlao.py dump                                        # 只读导出实时将池到 data/live.json

前置：游戏打开「斗地主 → 禁将」界面，当前方案必须是 profile.json 的 scheme（默认 2003）。
--offline：不连游戏，用 data/live_dump.json + scheme_ids.json 的旧快照演练（只用于开发/对照）。
禁不掉 = 游戏 VO 判定（官阶不够）∪ data/unbannable.json 里实测「点了 banLen 不涨」的。
"""
import argparse, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine


# ---------------- 读状态 ----------------
def state_offline():
    lst = engine.load("live_dump.json") or []
    sch = engine.load("scheme_ids.json") or {}
    prof = engine.profile()
    ids = set(sch.get("p%s" % prof["scheme"]) or [])
    for x in lst:
        x["banned"] = x["id"] in ids or x.get("base") in ids
        x["canban"] = None; x["enable"] = None
    return {"list": lst, "banTotal": prof.get("offline_ban_total", 340), "banLen": len(ids),
            "curConfigID": sch.get("usePlanID"), "src": "offline"}


def state_live():
    import apply
    r = apply.dump2()
    if r.get("err"):
        raise SystemExit("读游戏失败：%s（确认游戏开着「斗地主 → 禁将」界面、CEF 9222 可连）" % r["err"])
    r["src"] = "live"
    return r


def digest(st):
    """→ perm[{full,banned}], unbannable(set), exp_names, vo_block{名字:所需官阶}"""
    by = {}
    for x in st["list"]:
        if not x.get("forever"):
            continue
        d = by.setdefault(x["full"], {"full": x["full"], "banned": False, "can": [], "rank": None})
        d["banned"] = d["banned"] or bool(x.get("banned"))
        if x.get("canban") is not None:
            d["can"].append(bool(x.get("canban")) and bool(x.get("enable")))
            if not x.get("canban"):
                d["rank"] = x.get("rank")
    perm = list(by.values())
    unb = set(engine.known_unbannable(st["banTotal"]))
    vo_block = {}
    for d in perm:
        if d["can"] and not any(d["can"]):        # 游戏 VO 明确说禁不了
            unb.add(d["full"]); vo_block[d["full"]] = d["rank"]
    exp = sorted(set(x["full"] for x in st["list"] if not x.get("forever")) - set(by))
    return perm, unb, exp, vo_block


def make_plan(st, rank):
    perm, unb, exp, vo_block = digest(st)
    p = engine.build_plan(perm, unb, rank, st["banTotal"], exp)
    p.update(exp_n=len(exp), vo_block=vo_block, st=st)
    return p


# ---------------- 打印 ----------------
TIER = {0: "T0禁不掉", 1: "T1有效将", 2: "T2压分位", 3: "T3陪跑", 4: "T4其余", 5: "T5垃圾"}


def fmt(r):
    v = r["v"]
    if not v:
        return "%s(无数据)" % r["full"]
    f = lambda x: "—" if x is None else "%+.1fpp" % (x * 100)   # edges 里是小数，0.01 = 1 个百分点
    return "%s[%s分 权%s 地%s 农%s%s]" % (r["full"], v["score"], v["weight"], f(v["lord"]), f(v["farm"]),
                                         " 低可信" if v["low_conf"] else "")


def report(p, verbose=False):
    st = p["st"]
    print("== 状态（%s）方案 %s | 已禁 %s/%s | 永久将 %d | 体验将 %d ==" % (
        st["src"], st.get("curConfigID"), st.get("banLen"), st["banTotal"], p["perm_n"], p["exp_n"]))
    print("必开数 K = %d − %d = %d   官阶档=%s   有效将权重 %d（农民位为正 %d，%s）" % (
        p["perm_n"], p["ban_total"], p["K"], p["rank"], p["tw"], p["fw"],
        "达标" if p["farm_ok"] else "不足一半→陪跑加弱势位惩罚"))
    if p["vo_block"]:
        print("游戏判定官阶不够、禁不掉 %d 个：%s" % (len(p["vo_block"]), "、".join(p["vo_block"])))
    for w in p["warn"]:
        print("⚠ " + w)
    if p["t1_missing"]:
        print("推荐有效将里你没有永久将的：" + "、".join(p["t1_missing"]))
    if p["t1_blocked"]:
        print("推荐有效将被剔除（陷阱/8分/无数据）：" + "、".join(p["t1_blocked"]))
    opn = [r for r in p["order"] if r["target_open"]]
    print("\n【开着的 %d 个，构成】" % len(opn))
    for t in range(6):
        rs = [r for r in opn if r["tier"] == t]
        if not rs:
            continue
        if t in (0, 1, 2) and not verbose:
            print("  %s %d 个：%s" % (TIER[t], len(rs), "、".join(r["full"] for r in rs)))
        else:
            print("  %s %d 个：" % (TIER[t], len(rs)))
            for r in rs:
                print("     " + fmt(r))
    print("\n【要解禁 %d 个】" % len(p["unban"]))
    for r in p["unban"]:
        print("   %s  %s" % (TIER[r["tier"]], fmt(r)))
    print("\n【要新禁 %d 个】（先禁最没用的）" % len(p["ban"]))
    for r in p["ban"]:
        print("   %s  %s" % (TIER[r["tier"]], fmt(r)))


# ---------------- 核验 ----------------
def checks(p):
    st, bad = p["st"], []
    opn = [r for r in p["order"] if not r["banned"]]
    nban = sum(1 for r in p["order"] if r["banned"])
    need = min(st["banTotal"], sum(1 for r in p["order"] if r["tier"] != 0))
    if st["src"] == "live" and st.get("banLen") != need:
        bad.append("天牢没禁满：banLen=%s，应为 %d" % (st.get("banLen"), need))
    elif st["src"] != "live" and nban < need:
        bad.append("天牢没禁满：%d/%d" % (nban, need))
    t1b = [r["full"] for r in p["order"] if r["tier"] == 1 and r["banned"] and r["target_open"]]
    if t1b:
        bad.append("推荐有效将被禁：" + "、".join(t1b))
    junk = [r["full"] for r in opn if r["tier"] == 5]
    if junk:
        bad.append("能禁的 8分/陷阱/无数据将开着：" + "、".join(junk))
    hi = [r["full"] for r in opn if r["tier"] == 4]
    if hi:
        bad.append("开着 5.5 分段以上的非推荐将：" + "、".join(hi))
    if p["unban"] or p["ban"]:
        bad.append("与最优方案还差：解禁 %d / 禁 %d" % (len(p["unban"]), len(p["ban"])))
    return bad


def do_verify(p):
    bad = checks(p)
    print("\n== 核验 ==")
    if not bad:
        print("✔ 全部通过：禁满上限 / 推荐将全开 / 能禁的 8分·陷阱 一个没开 / 陪跑全在 ≤5.5 分段")
    for b in bad:
        print("✘ " + b)
    return not bad


# ---------------- 执行 ----------------
def guard(st):
    prof = engine.profile()
    cid = st.get("curConfigID")
    if cid in prof.get("protect_schemes", []) or cid != prof["scheme"]:
        raise SystemExit("当前方案是 %s，不是允许改的 %s，中止（请在游戏里切到方案 %s 再来）" % (cid, prof["scheme"], prof["scheme"]))


def execute(rank, rounds=3):
    import apply
    for rd in range(1, rounds + 1):
        st = state_live(); guard(st)
        p = make_plan(st, rank)
        if not p["unban"] and not p["ban"]:
            print("第 %d 轮：已是最优，无需改动" % rd)
            return p
        print("第 %d 轮：解禁 %d / 禁 %d" % (rd, len(p["unban"]), len(p["ban"])))
        newly = []
        for r in p["unban"]:
            ok, info = apply.toggle3(r["full"], False)
            print("  解禁 %-8s %s %s" % (r["full"], "ok" if ok else "失败", "" if ok else info))
        for r in p["ban"]:
            cur = (apply.ev(apply.JS_STATUS) or {}).get("banLen")
            if cur is not None and cur >= st["banTotal"]:
                print("  已禁满 %s，停止" % cur); break
            ok, info = apply.toggle3(r["full"], True)
            if not ok and not info.get("skip") and info.get("delta") == 0:
                newly.append(r["full"])           # 点了 banLen 不涨 = 禁不掉
            print("  禁   %-8s %s %s" % (r["full"], "ok" if ok else "失败", "" if ok else info))
        if newly:
            engine.add_unbannable(st["banTotal"], newly)
            print("  新发现禁不掉，已记入 unbannable.json：" + "、".join(newly))
        time.sleep(0.5)
    return make_plan(state_live(), rank)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["plan", "run", "verify", "dump"])
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--rank", choices=["normal", "big"])
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    rank = a.rank or engine.profile().get("rank", "normal")

    if a.cmd == "dump":
        st = state_live()
        print("已写 data/live.json：%d 条，方案 %s，禁 %s/%s" % (len(st["list"]), st.get("curConfigID"), st["banLen"], st["banTotal"]))
        return
    if a.cmd == "run":
        if a.offline:
            raise SystemExit("run 不能 --offline")
        if not a.yes:
            raise SystemExit("执行会改游戏天牢。先跑 plan 给用户看清单，用户确认后再加 --yes")
        p = execute(rank)
        report(p, a.v)
        sys.exit(0 if do_verify(p) else 1)
    st = state_offline() if a.offline else state_live()
    p = make_plan(st, rank)
    report(p, a.v)
    if a.cmd == "verify":
        sys.exit(0 if do_verify(p) else 1)


if __name__ == "__main__":
    main()
