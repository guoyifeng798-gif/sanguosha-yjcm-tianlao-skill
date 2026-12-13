# -*- coding: utf-8 -*-
"""天牢自动禁将 —— 唯一入口（全官阶）。

  python tianlao.py plan [--offline] [--rank normal|big] [-v]   # 只读演练：三份清单，不碰游戏状态
  python tianlao.py run  --yes                                  # 执行：先解禁后禁，逐个 toggle3，完了自动 verify
  python tianlao.py verify [--offline]                          # 只读核验
  python tianlao.py dump                                        # 只读导出实时将池到 data/live.json

前置：游戏打开「斗地主 → 禁将」界面，当前方案必须是 profile.json 的 scheme（默认 2003）。
--offline：不连游戏，用 data/live_dump.json + scheme_ids.json 的旧快照演练（只用于开发/对照）。
官阶档：按游戏读到的天牢上限自动判定（engine.detect_rank）。
  普通档（校尉…骠骑将军）用 roster.json；大将军档（大将军、大司马）用 roster_big.json，两边互不读取。
  --rank 与自动判定不一致时：plan/verify 只当模拟看；run 直接中止。
禁不掉 = 游戏 VO 判定（官阶不够）∪ data/unbannable.json 里实测「点了 banLen 不涨」的（按官阶分组）。
"""
import argparse, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine

RANK_NAME = {"normal": "普通档", "big": "大将军档"}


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
    """→ perm[{full,banned}], exp_names, vo_block{名字:所需官阶}"""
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
    vo_block = {}
    for d in perm:
        if d["can"] and not any(d["can"]):        # 游戏 VO 明确说禁不了
            vo_block[d["full"]] = d["rank"]
    exp = sorted(set(x["full"] for x in st["list"] if not x.get("forever")) - set(by))
    return perm, exp, vo_block


def make_plan(st, want=None, strict=False):
    """want: 手动指定的档（None=自动）。strict=True（run 用）：指定档与判定不一致、或上限靠估算，都中止"""
    perm, exp, vo_block = digest(st)
    det, title, rwarn = engine.detect_rank(st["banTotal"], len(perm), len(vo_block))
    rank, sim = det, False
    if want and want != det:
        msg = "指定了%s，但按游戏天牢上限 %s 判定是%s（%s）" % (RANK_NAME[want], st["banTotal"], RANK_NAME[det], title)
        if strict:
            raise SystemExit(msg + "，中止执行（去掉 --rank，或把 profile.json 的 rank 改回 auto）")
        rank, sim = want, True
        rwarn.append(msg + "：以下只是模拟，不能照着 run")
        if want == "big":
            title = "大将军"
            vo_block = {}        # 模拟：假设升到大将军后，现在判定禁不掉的都能禁
        else:
            title = "模拟普通档"
    ukey = title if rank == "big" else st["banTotal"]
    unb = set(engine.known_unbannable(ukey)) | set(vo_block)
    bt, bt_note = engine.effective_ban_total(rank, title, st["banTotal"], len(perm))
    if strict and bt_note:
        raise SystemExit("天牢上限是估算的（%s），实盘不敢按估算值禁将，中止。"
                         "先跑 plan / dump 看游戏真实读数，核对后再改代码" % bt_note)
    if bt_note:
        rwarn.append(bt_note)
    p = engine.build_plan(perm, unb, rank, bt, exp)
    p.update(exp=exp, exp_n=len(exp), vo_block=vo_block, st=st, title=title, sim=sim,
             rank_warn=rwarn, ukey=ukey)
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
    print("== %s · %s%s ==" % (RANK_NAME[p["rank"]], p["title"], "【模拟】" if p["sim"] else ""))
    print("状态（%s）方案 %s | 已禁 %s/%s | 永久将 %d | 体验将 %d" % (
        st["src"], st.get("curConfigID"), st.get("banLen"), st["banTotal"], p["perm_n"], p["exp_n"]))
    farm = "大将军档不要求" if p["rank"] == "big" else ("达标" if p["farm_ok"] else "不足一半→陪跑加弱势位惩罚")
    print("必开数 K = %d − %d = %d   有效将权重 %d（农民位为正 %d，%s）" % (
        p["perm_n"], p["ban_total"], p["K"], p["tw"], p["fw"], farm))
    for w in p["rank_warn"]:
        print("⚠ " + w)
    if p["vo_block"]:
        print("游戏判定官阶不够、禁不掉 %d 个：%s" % (len(p["vo_block"]), "、".join(p["vo_block"])))
    for w in p["warn"]:
        print("⚠ " + w)
    if p["slots"]:
        print("\n【12 将落位】")
        for s in p["slots"]:
            print("  %-6s（%s段）→ %s  %s" % (s["core"], s["seg"], s["use"] or "—", s["how"]))
    exps = set(p["exp"])
    miss_exp = [n for n in p["t1_missing"] if n in exps]
    miss = [n for n in p["t1_missing"] if n not in exps]
    if miss_exp:
        print("有效将里是体验将的（禁不掉、本来就开着、不占 K）：" + "、".join(miss_exp))
    if miss:
        print("推荐有效将里你没有永久将的：" + "、".join(miss))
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
    need = min(p["ban_total"], sum(1 for r in p["order"] if r["tier"] != 0))
    if st["src"] == "live" and st.get("banLen") != need:
        bad.append("天牢没禁满：banLen=%s，应为 %d" % (st.get("banLen"), need))
    elif st["src"] != "live" and nban < need:
        bad.append("天牢没禁满：%d/%d" % (nban, need))
    t1b = [r["full"] for r in p["order"] if r["tier"] == 1 and r["banned"] and r["target_open"]]
    if t1b:
        bad.append(("12 将/替补被禁：" if p["rank"] == "big" else "推荐有效将被禁：") + "、".join(t1b))
    # 低官阶 K 很大时 T4/T5 也可能该开；只报「开着、但按方案不该开」的
    junk = [r["full"] for r in opn if r["tier"] == 5 and not r["target_open"]]
    if junk:
        bad.append("能禁的 8分/陷阱/无数据将开着：" + "、".join(junk))
    hi = [r["full"] for r in opn if r["tier"] == 4 and not r["target_open"]]
    if hi:
        bad.append("开着不该开的 5.5 分段以上非推荐将：" + "、".join(hi))
    if p["unban"] or p["ban"]:
        bad.append("与最优方案还差：解禁 %d / 禁 %d" % (len(p["unban"]), len(p["ban"])))
    return bad


def do_verify(p):
    bad = checks(p)
    print("\n== 核验 ==")
    if not bad:
        print("✔ 全部通过：禁满上限 / %s全开 / 不该开的 8分·陷阱·高分非推荐 一个没开"
              % ("12 将及替补" if p["rank"] == "big" else "推荐将"))
    for b in bad:
        print("✘ " + b)
    return not bad


# ---------------- 执行 ----------------
def guard(st):
    prof = engine.profile()
    cid = st.get("curConfigID")
    if cid in prof.get("protect_schemes", []) or cid != prof["scheme"]:
        raise SystemExit("当前方案是 %s，不是允许改的 %s，中止（请在游戏里切到方案 %s 再来）" % (cid, prof["scheme"], prof["scheme"]))


def execute(want, rounds=3):
    import apply
    for rd in range(1, rounds + 1):
        st = state_live(); guard(st)
        p = make_plan(st, want, strict=True)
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
            if cur is not None and cur >= p["ban_total"]:
                print("  已禁满 %s，停止" % cur); break
            ok, info = apply.toggle3(r["full"], True)
            if not ok and not info.get("skip") and info.get("delta") == 0:
                newly.append(r["full"])           # 点了 banLen 不涨 = 禁不掉
            print("  禁   %-8s %s %s" % (r["full"], "ok" if ok else "失败", "" if ok else info))
        if newly:
            engine.add_unbannable(p["ukey"], newly)
            print("  新发现禁不掉，已记入 unbannable.json：" + "、".join(newly))
        time.sleep(0.5)
    return make_plan(state_live(), want, strict=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["plan", "run", "verify", "dump"])
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--rank", choices=["normal", "big"])
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    want = a.rank or engine.profile().get("rank", "auto")
    if want not in ("normal", "big"):
        want = None                                 # auto：按游戏天牢上限判定

    if a.cmd == "dump":
        st = state_live()
        print("已写 data/live.json：%d 条，方案 %s，禁 %s/%s" % (len(st["list"]), st.get("curConfigID"), st["banLen"], st["banTotal"]))
        return
    if a.cmd == "run":
        if a.offline:
            raise SystemExit("run 不能 --offline")
        if not a.yes:
            raise SystemExit("执行会改游戏天牢。先跑 plan 给用户看清单，用户确认后再加 --yes")
        p = execute(want)
        report(p, a.v)
        sys.exit(0 if do_verify(p) else 1)
    st = state_offline() if a.offline else state_live()
    p = make_plan(st, want)
    report(p, a.v)
    if a.cmd == "verify":
        sys.exit(0 if do_verify(p) else 1)


if __name__ == "__main__":
    main()
