# -*- coding: utf-8 -*-
"""天牢执行器 —— 通过 CEF 调试端口(127.0.0.1:9222)操作游戏内的禁将界面。

前置：游戏必须打开「斗地主 → 禁将」面板，且 CEF 调试端口可访问。
说明：本工具走游戏内部逻辑（不依赖鼠标坐标，鼠标自动化在此环境无效）。
改游戏只走 tianlao.py run（带方案检查、--yes、verify）；这里的命令行只有只读查询。

用法（只读）：
  python apply.py status                    # 查看当前禁将状态
  python apply.py query 武将名               # 读 UI Selected 判断某将真实禁/开
  python apply.py canban 名单.txt            # 批量查询（每行一个全名）
"""
import json, os, time, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
LIVE_F = os.path.join(DATA, "live.json")
from cdp import evaluate

# ---------- JS 片段（Laya 对象遍历，避开鼠标坐标） ----------
# 用 __WALK__ / __ARG__ token 替换，避免 % 格式化转义坑
JS_WALK = "function walk(n){if(n.constructor&&n.constructor.name==='AutoPrisonFightLordPoolWindow')w=n;var c=n._children||[];for(var i=0;i<c.length;i++)walk(c[i])}"

def _tpl(body):
    return body.replace("__WALK__", JS_WALK)

JS_STATUS = _tpl(r"""
(function(){var w=null;__WALK__ walk(Laya.stage);
 if(!w)return {err:'no window'};
 return {banIds:w.banGeneralIDs.slice(0),banLen:w.banGeneralIDs.length,banTotal:w.banTotal,cntText:w.banCurCnt&&w.banCurCnt.text};
})()
""")

# 搜索 → 等 Laya 渲染 → 按 RendererIndex 取 cell → 校验数据；A.want 为 null 时只读
JS_TGL = _tpl(r"""
(function(){var A=__ARG__;var w=null;__WALK__ walk(Laya.stage);
 if(!w)return Promise.resolve({err:'no window'});
 return new Promise(function(resolve){
   w.searchView.text=A.key; w.updatePanel();
   setTimeout(function(){
     var dp=w.panel.DataProvider||[];
     var idx=-1;
     for(var i=0;i<dp.length;i++){ if((dp[i].GeneralFullNameText||'')===A.name){ idx=i; break; } }
     if(idx<0) return resolve({err:'dp里没找到', dpLen:dp.length});
     var ui=null, keys=Object.keys(w.panel.itemUIDic||{});
     for(var k=0;k<keys.length;k++){ var u=w.panel.itemUIDic[keys[k]]; if(u && u.RendererIndex===idx){ ui=u; break; } }
     if(!ui && w.panel.GetDrawRenderer){ try{ ui=w.panel.GetDrawRenderer(idx); }catch(e){} }
     if(!ui) return resolve({err:'无渲染器', idx:idx});
     var d=ui.RendererData;
     if(!d || (d.GeneralFullNameText||'')!==A.name) return resolve({err:'数据不符', got:(d&&d.GeneralFullNameText), idx:idx});
     var before=w.banGeneralIDs.length;
     var sel=!!ui.Selected;
     if(A.want===null || sel===A.want) return resolve({ok:true, skipped:true, before:before, selected:sel, full:A.name, idx:idx, dpLen:dp.length});
     w.onItemClick(null, d, ui);
     var now=w.banGeneralIDs.length;
     resolve({ok:true, skipped:false, before:before, after:now, selected:sel, full:A.name});
   }, 220);
 });
})()
""")

def ev_json(tpl, obj):
    return _eval_expr(tpl.replace("__ARG__", json.dumps(obj, ensure_ascii=False)))

def query(nm):
    """只读查询该将当前是否被禁(Selected)。返回 (True/False/None, 原始结果)"""
    r = ev_json(JS_TGL, {"key": core_name(nm), "name": nm, "want": None})
    if not isinstance(r, dict) or r.get("err"):
        return None, r
    return r.get("selected"), r

def toggle3(nm, want_banned, wait=0.55):
    """异步稳健版: 搜索 -> 等Laya渲染 -> 按RendererIndex取cell -> 校验数据 -> onItemClick -> 读权威banLen
    返回 (ok:bool, info:dict)
    """
    before = (ev(JS_STATUS) or {}).get("banLen")
    r = ev_json(JS_TGL, {"key": core_name(nm), "name": nm, "want": bool(want_banned)})
    if not isinstance(r, dict):
        return False, {"err": "no result"}
    if r.get("err"):
        return False, r
    time.sleep(wait)
    st = ev(JS_STATUS) or {}
    after = st.get("banLen")
    delta = (after - before) if (before is not None and after is not None) else None
    expect = 1 if want_banned else -1
    if r.get("skipped"):
        # 已是目标状态
        ok = (delta == 0)
        return ok, {"skip": True, "before": before, "after": after, "sel": r.get("selected")}
    ok = (delta == expect)
    return ok, {"before": before, "after": after, "delta": delta, "sel": r.get("selected"), "note": "" if ok else "未按预期变化"}

# dump：「能否禁」读 FightLandlordConfiger 的 VO（武将信息对象上的 g.CanBan 是错的对象，几乎全是 false）
# 可禁 = VO.EnableForbidden && 永久 && VO.CanBan；CanBan=false 且其余满足 = 官阶不够
# 已禁 = id 或 base 在 banGeneralIDs 里（最终仍以 ui.Selected / banLen 为准）
# 这两个类不在 window 上，由 cdp.call_with_scope 从闭包作用域取出后作为参数传入
JS_DUMP2 = _tpl(r"""
function(FightLandlordConfiger, GameGeneralManager){var w=null;__WALK__ walk(Laya.stage);
 if(!w)return {err:'no window'};
 w.searchView.text='';
 var C=FightLandlordConfiger.GetInstance(), G=GameGeneralManager.GetInstance();
 var bs={}; for(var j=0;j<w.banGeneralIDs.length;j++) bs[String(w.banGeneralIDs[j])]=1;
 var all=w.getAllGeneralInfos(w.modeID)||[], out=[];
 for(var i=0;i<all.length;i++){
   var g=all[i], t=g, base=g.BaseGeneralID||g.id;
   if(g.BaseGeneralID){ try{ t=G.GetGeneralInfoById(g.BaseGeneralID)||g; }catch(e){} }
   var a=null;
   try{ a=C.GetGeneralVOByGeneralID(g.id); }catch(e){}
   if(!a && g.BaseGeneralID){ try{ a=C.GetGeneralVOByGeneralID(g.BaseGeneralID); }catch(e){} }
   var rank=null; if(a && a.GetOfficialRankName){ try{ rank=a.GetOfficialRankName(); }catch(e){} }
   out.push({id:g.id, base:base, name:g.generalName||'', full:g.GeneralFullNameText||'', key:g.searchkey||'',
     forever:g.IsForeverSelf===true, tforever:(t&&t.IsForeverSelf===true), self:g.IsSelfGeneral===true,
     canban:(a? !!a.CanBan : null), enable:(a? !!a.EnableForbidden : null), rank:rank,
     rawEnable:(a? String(a.EnableForbidden) : null), rawCanBan:(a? String(a.CanBan) : null),
     banned:!!(bs[String(g.id)]||bs[String(base)])});
 }
 return {list:out, banLen:w.banGeneralIDs.length, banTotal:w.banTotal, curConfigID:w.curConfigID, modeID:w.modeID,
         cntText:(w.banCurCnt&&w.banCurCnt.text)};
}
""")

def dump2(save=True):
    """只读。返回 dict(list, banLen, banTotal, curConfigID, modeID)；失败返回 {'err':...}"""
    from cdp import call_with_scope
    resp = call_with_scope(JS_DUMP2, ["FightLandlordConfiger", "GameGeneralManager"])
    res = resp.get("result", {})
    if "exceptionDetails" in res:
        return {"err": str(res["exceptionDetails"])[:300]}
    r = (res.get("result") or {}).get("value")
    if not isinstance(r, dict) or r.get("err") or not isinstance(r.get("list"), list):
        return {"err": r.get("err") if isinstance(r, dict) else repr(r)}
    if save:
        r["ts"] = time.strftime("%Y-%m-%d %H:%M:%S")
        json.dump(r, open(LIVE_F, "w", encoding="utf-8"), ensure_ascii=False)
    return r

def ev(tpl, arg=""):
    # __ARG__ 用裸值替换(不加引号)：搜索词用 json.dumps 加引号，ID 直接当数字
    if "__ARG__" in tpl:
        val = json.dumps(arg, ensure_ascii=False) if isinstance(arg, str) and not arg.isdigit() else str(arg)
        expr = tpl.replace("__ARG__", val)
    else:
        expr = tpl
    return _eval_expr(expr)

def _eval_expr(expr):
    r = evaluate(expr)
    res = r.get("result", {}).get("result", {})
    if "exceptionDetails" in r.get("result", {}):
        return {"err": str(r["result"]["exceptionDetails"])[:300]}
    return res.get("value")

PREFIXES = ("界SP", "界", "神", "威", "谋", "星", "乐", "武", "SP", "冥")
def core_name(nm):
    for p in PREFIXES:
        if nm.startswith(p) and len(nm) > len(p):
            return nm[len(p):]
    return nm

def main():
    ap = argparse.ArgumentParser(description="天牢执行器（只读查询）")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("status")
    sub.add_parser("query").add_argument("name")
    sub.add_parser("canban").add_argument("namesfile")
    args = ap.parse_args()
    if args.cmd == "status":
        print(json.dumps(ev(JS_STATUS), ensure_ascii=False))
    elif args.cmd == "query":
        sel, info = query(args.name)
        print("查询失败: %s" % json.dumps(info, ensure_ascii=False)[:200] if sel is None
              else "%s: %s" % (args.name, "【已禁】" if sel else "【开着】"))
    elif args.cmd == "canban":
        names = [ln.strip() for ln in open(args.namesfile, encoding="utf-8") if ln.strip() and not ln.startswith("#")]
        cnt = {"禁": 0, "开": 0, "查不到": 0}
        for n in names:
            sel, _ = query(n)
            tag = "禁" if sel is True else "开" if sel is False else "查不到"
            cnt[tag] += 1
            print("  %-14s %s" % (n, tag))
        print("合计: 禁 %d / 开 %d / 查不到 %d" % (cnt["禁"], cnt["开"], cnt["查不到"]))
    else:
        ap.print_help()

if __name__ == "__main__":
    main()
