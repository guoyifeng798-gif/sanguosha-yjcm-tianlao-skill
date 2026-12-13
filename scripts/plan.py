# -*- coding: utf-8 -*-
"""天牢决策引擎 —— skill 的核心分析工具。

把三类判据整合成一个命令：
  1) UP主分数段规则（roster.json）：决定开哪些分数段、每段的推荐前缀
  2) 位置分离判据（edges.json）：剔除靠单一位置吃饭的陷阱将
  3) 样本门槛：C表样本太薄的不下结论

判据优先级（来自 references/up_rules.md）：
  分数段 > 权重 > 位置分离超额 > C表样本量
  绝不用「总胜率」排序（被地主占比污染）。

用法（cwd 需为 scripts/ 目录，或传绝对路径）：
  python plan.py pick [--n 40] [--seg all|7|7.5|...]   # 选将推荐
  python plan.py ban  [--cap 340]                       # 禁将候选（按UP主轴排除推荐的将）
  python plan.py info 武将名                            # 查单将全维度
  python plan.py roster                                 # 打印UP完整名单+推荐前缀
"""
import json, os, sys, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")

def load(name):
    return json.load(open(os.path.join(DATA, name), encoding="utf-8"))

E = load("edges.json")           # {name: {A/B/C: {...}}}
R = load("roster.json")          # UP名单 + trap
ZK = set((R.get("zhakuang") or {}).get("names") or [])   # 炸框位白名单：永不优先禁、不算有效将
TRAP = set(R["trap_names"])

# 分数段名 -> 分值（UP主口径；9分≈8.5）
SEG_SCORE = {
    "人权": None, "9": 9000, "8.5": 8500, "8": 8000,
    "7.5": 7500, "7": 7000, "6.5": 6500, "6": 6000,
    "5.5": 5500, "5": 5000, "≤4000": 4000,
}
# UP主不碰8分；9分只匹配≤自身，安全
AVOID_SEG = {"8"}

def get(name):
    """返回单将的多维度字典，样本不足的位置超额返回 None"""
    d = E.get(name)
    if not d or "A" not in d:
        return None
    a, b, c = d["A"], d.get("B", {}), d.get("C", {})
    def ov(t, f):
        return (t or {}).get(f)
    return {
        "name": name, "score": a["score"], "weight": a["weight"],
        "A": {"wr": a.get("tot_wr"), "n": a.get("tot_n") or 0,
              "el": ov(a, "edge_lord_wr"), "ef": ov(a, "edge_farm_wr")},
        "B": {"wr": b.get("tot_wr"), "n": b.get("tot_n") or 0,
              "el": ov(b, "edge_lord_wr"), "ef": ov(b, "edge_farm_wr")},
        "C": {"wr": c.get("tot_wr"), "n": c.get("tot_n") or 0,
              "el": ov(c, "edge_lord_wr"), "ef": ov(c, "edge_farm_wr")},
        "trap": name in TRAP,
    }

def weakest(v, t="A", c_min=100):
    """最弱位置超额：A表地主/农民取小；C表达到样本门槛也计入。
    C表<100场视为不可判，不纳入（避免薄样本虚高）。"""
    vals = [v[t]["el"] or 0, v[t]["ef"] or 0]
    if v["C"]["n"] >= c_min:
        vals += [v["C"]["el"] or 0, v["C"]["ef"] or 0]
    return min(vals)

def risk(v):
    w = weakest(v)
    if v["C"]["n"] < 100:
        return "未知:C表<100场"
    if w >= 0:
        return "低:两位置都不亏"
    if w >= -0.03:
        return "中:某位置小亏<3pp"
    if w >= -0.08:
        return "高:某位置亏3~8pp"
    return "极高:亏>8pp"

def dual_positive(v):
    """C表双位置都正（高手局两位置都不亏）——核心可靠性判据"""
    return v["C"]["n"] >= 1000 and (v["C"]["el"] or 0) > 0 and (v["C"]["ef"] or 0) > 0

def seg_of(score):
    if score is None: return "?"
    if score <= 4000: return "≤4000"
    if score >= 9000: return "9"
    if score >= 8500: return "8.5"
    if score >= 8000: return "8"
    for s in (7500, 7000, 6500, 6000, 5500, 5000):
        if score >= s: return str(s // 1000) + ("." + str(s % 1000 // 100) if s % 1000 else "")
    if score >= 4500: return "5"   # 4500 归入 5 分档（UP口径）
    return "?"

def cmd_info(name):
    v = get(name)
    if not v:
        print("未找到:", name, "（数据只有738将，或名字不匹配）")
        return
    print(f"\n=== {name} ===")
    print(f"分数 {v['score']}  权重 {v['weight']}  段位 {seg_of(v['score'])}  "
          f"陷阱将 {'是' if v['trap'] else '否'}")
    for t in ("A", "B", "C"):
        x = v[t]
        print(f"  {t}: 总胜率 {x['wr']:.4f} (n={x['n']})  "
              f"地超额 {x['el']:+.4f}  农超额 {x['ef']:+.4f}" if x["el"] is not None
              else f"  {t}: 无数据")
    print(f"  最弱位置 {weakest(v)*100:+.2f}pp  双位置优(C表) {'★' if dual_positive(v) else '否'}  "
          f"风险 {risk(v)}")

def collect_valid():
    """所有有A表数据、样本达标、非陷阱的将"""
    out = []
    for name in E:
        if name in TRAP: continue
        v = get(name)
        if not v: continue
        if v["A"]["n"] < 5000: continue
        out.append(v)
    return out

def cmd_pick(n, seg):
    """选将推荐：按UP主轴，双位置正优先，最弱位置排序；剔除8分与陷阱"""
    print(f"\n===== 选将推荐 Top{n}  分数段={seg} =====")
    print("判据: 剔除8分+陷阱 → C表双位置正优先 → 最弱位置超额降序\n")
    rows = []
    for v in collect_valid():
        s = seg_of(v["score"])
        if s in AVOID_SEG: continue
        if seg != "all" and s != seg: continue
        tier = 0 if dual_positive(v) else 1
        rows.append((tier, -weakest(v), v))
    rows.sort(key=lambda x: (x[0], x[1]))
    hdr = f"{'#':<4}{'武将':<12}{'分':<6}{'权':<4}{'段':<6}{'最弱':<9}{'C地':<8}{'C农':<8}{'C场':<7}{'双优':<5}{'风险'}"
    print(hdr); print("-" * len(hdr))
    for i, (tier, _, v) in enumerate(rows[:n], 1):
        c = v["C"]
        cel = f"{c['el']*100:+.2f}" if c["el"] is not None else "  -  "
        cef = f"{c['ef']*100:+.2f}" if c["ef"] is not None else "  -  "
        print(f"{i:<4}{v['name']:<12}{v['score']:<6}{v['weight']:<4}{seg_of(v['score']):<6}"
              f"{weakest(v)*100:+7.2f}pp {cel:<8}{cef:<8}{c['n']:<7}"
              f"{'★' if dual_positive(v) else ' ':<5}{risk(v)}")
    return rows

def cmd_ban(cap):
    """禁将候选：UP主轴之外的高权重/高分将。真正要开的是 roster 里的推荐将，其余按权重+分数禁。
    注意：低分(≤4000)填充将默认保留，不主动禁（除非为凑数）。"""
    recommended = set()
    for t in R["tiers"]:
        for nm in t["names"][:t["recommend_n"]]:
            recommended.add(nm)
    recommended |= TRAP  # 陷阱将也不能开，但用于"禁"的名单里标记
    print(f"\n===== 禁将逻辑说明 =====")
    print(f"保底规则: 将池约533将，最多禁{cap}，至少保留约193 → 实际能禁的空间有限")
    print(f"UP主推荐要开的将（不碰）: {len(recommended)} 个")
    print("主轴: 低分≤4000是填充物(权重4,基本抽不到) → 优先禁【高分+高权重但不在推荐名单】的将\n")
    rows = []
    for v in collect_valid():
        if v["name"] in recommended: continue
        if seg_of(v["score"]) in AVOID_SEG: continue
        rows.append(v)
    # 禁将优先级：分数高、权重高（稀释贡献大），样本厚优先
    rows.sort(key=lambda x: (-x["score"], -x["weight"], -x["A"]["n"]))
    hdr = f"{'#':<4}{'武将':<12}{'分':<6}{'权':<4}{'段':<6}{'总胜':<8}{'最弱':<9}{'C场':<7}{'建议'}"
    print(hdr); print("-" * len(hdr))
    for i, v in enumerate(rows[:60], 1):
        note = "优先禁(高权高分)" if v["weight"] >= 10 else ("次选" if v["weight"] >= 6 else "填充可留")
        print(f"{i:<4}{v['name']:<12}{v['score']:<6}{v['weight']:<4}{seg_of(v['score']):<6}"
              f"{(v['A']['wr'] or 0)*100:7.2f}% {weakest(v)*100:+7.2f}pp {v['C']['n']:<7}{note}")
    print(f"\n（共 {len(rows)} 个可禁候选；按分数/权重排序。低分填充将不必全禁，留够保底即可）")

def cmd_roster():
    print("\n===== UP主完整构筑名单（2026年12月）=====")
    for t in R["tiers"]:
        names = t["names"]
        n = t["recommend_n"]
        print(f"\n【{t['label']}】共{len(names)}个，推荐前{n}个")
        shown = "、".join(names[:n]) if n else "（凑数/炸框，多数不玩）"
        rest = "、".join(names[n:]) if n and n < len(names) else ""
        print(f"  推荐: {shown}")
        if rest:
            print(f"  靠后(不稳/陷阱): {rest}")
        print(f"  → {t['note']}")
    print(f"\n【陷阱将 {len(TRAP)} 个,一律剔除】")
    print("  " + "、".join(sorted(TRAP)))

def cmd_coverage():
    """检查UP名单推荐将的数据覆盖度：缺失=新将/冷门将,只能信UP名单无法用数据验证"""
    print("\n===== UP推荐名单 vs 胜率数据覆盖度 =====")
    print("缺失的将 = 数据里查不到（新将/冷门将），只能按UP名单开，无法用胜率验证 → 标注失效条件\n")
    allmiss = []
    for t in R["tiers"]:
        rec = t["names"][:t["recommend_n"]] if t["recommend_n"] else t["names"]
        miss = [n for n in rec if not get(n)]
        allmiss += miss
        print("【%s】推荐%d个: 命中%d 缺失%d" %
              (t["label"], len(rec), len(rec) - len(miss), len(miss)))
        if miss: print("   缺失:", "、".join(miss))
    print("\n结论: 共 %d 个推荐将数据缺失 → 这些按UP口播开，不下数据结论" % len(allmiss))

def main():
    ap = argparse.ArgumentParser(description="天牢决策引擎")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("pick"); p.add_argument("--n", type=int, default=40)
    p.add_argument("--seg", default="all")
    b = sub.add_parser("ban"); b.add_argument("--cap", type=int, default=340)
    sub.add_parser("roster")
    sub.add_parser("coverage")
    i = sub.add_parser("info"); i.add_argument("name")
    args = ap.parse_args()
    if args.cmd == "pick": cmd_pick(args.n, args.seg)
    elif args.cmd == "ban": cmd_ban(args.cap)
    elif args.cmd == "roster": cmd_roster()
    elif args.cmd == "coverage": cmd_coverage()
    elif args.cmd == "info": cmd_info(args.name)
    else: ap.print_help()

if __name__ == "__main__":
    main()
