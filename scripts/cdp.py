# -*- coding: utf-8 -*-
"""轻量 CDP 客户端：连接游戏 CEF 调试端口，执行 JS 并取回结果。
用法：python cdp.py "<JS表达式>"  或  python cdp.py --file script.js
"""
import sys, json, urllib.request
import websocket  # websocket-client

def get_ws():
    pages = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=3))
    for p in pages:
        if p.get("type") == "page" and p.get("webSocketDebuggerUrl"):
            return p["webSocketDebuggerUrl"]
    raise RuntimeError("没有可用的 page target")

def evaluate(expr):
    ws = websocket.create_connection(get_ws(), timeout=15)
    msg = {
        "id": 1,
        "method": "Runtime.evaluate",
        "params": {
            "expression": expr,
            "returnByValue": True,
            "awaitPromise": True,
            "userGesture": True,
        },
    }
    ws.send(json.dumps(msg))
    while True:
        resp = json.loads(ws.recv())
        if resp.get("id") == 1:
            ws.close()
            return resp

# 游戏的类（FightLandlordConfiger、GameGeneralManager 等）是打包模块里的局部变量，不挂在 window 上。
# 从禁将窗口 onItemClick 闭包的 [[Scopes]] 里取出它们的引用，作为参数传给 decl（一个 JS 函数声明）。
FIND_FN = r"""
(function(){
  var w=null;
  function walk(n){if(n.constructor&&n.constructor.name==='AutoPrisonFightLordPoolWindow')w=n;var c=n._children||[];for(var i=0;i<c.length;i++)walk(c[i])}
  walk(Laya.stage);
  return w ? w.onItemClick : null;
})()
"""

def call_with_scope(decl, names):
    """decl: 'function(A,B){...}'；names: ['A','B']（按参数顺序）。返回与 evaluate 相同结构的 resp"""
    ws = websocket.create_connection(get_ws(), timeout=30)
    seq = [0]
    def call(method, params):
        seq[0] += 1
        ws.send(json.dumps({"id": seq[0], "method": method, "params": params}))
        while True:
            r = json.loads(ws.recv())
            if r.get("id") == seq[0]:
                return r
    def fail(msg):
        ws.close()
        return {"result": {"exceptionDetails": {"text": msg}}}
    try:
        fn = call("Runtime.evaluate", {"expression": FIND_FN})["result"]["result"]
        if fn.get("type") != "function":
            return fail("no window（禁将界面没开）")
        internal = call("Runtime.getProperties", {"objectId": fn["objectId"]})["result"].get("internalProperties") or []
        sc = [x for x in internal if x["name"] == "[[Scopes]]"]
        if not sc:
            return fail("no [[Scopes]]")
        scopes = call("Runtime.getProperties", {"objectId": sc[0]["value"]["objectId"], "ownProperties": True})["result"]["result"]
        found = {}
        for s in scopes:
            oid = (s.get("value") or {}).get("objectId")
            if not oid:
                continue
            for v in call("Runtime.getProperties", {"objectId": oid, "ownProperties": True})["result"].get("result", []):
                if v["name"] in names and v["name"] not in found and (v.get("value") or {}).get("objectId"):
                    found[v["name"]] = v["value"]["objectId"]
            if len(found) == len(names):
                break
        miss = [n for n in names if n not in found]
        if miss:
            return fail("scope 里找不到: " + ",".join(miss))
        r = call("Runtime.callFunctionOn", {"objectId": fn["objectId"], "functionDeclaration": decl,
                                            "arguments": [{"objectId": found[n]} for n in names],
                                            "returnByValue": True, "awaitPromise": True})
        ws.close()
        return r
    except Exception as e:
        try: ws.close()
        except Exception: pass
        return {"result": {"exceptionDetails": {"text": "cdp: " + repr(e)}}}

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python cdp.py <JS表达式>")
        sys.exit(1)
    if sys.argv[1] == "--file":
        expr = open(sys.argv[2], encoding="utf-8").read()
    else:
        expr = sys.argv[1]
    r = evaluate(expr)
    res = r.get("result", {}).get("result", {})
    if "exceptionDetails" in r.get("result", {}):
        print("EXCEPTION:", json.dumps(r["result"]["exceptionDetails"], ensure_ascii=False)[:800])
    val = res.get("value", res.get("description"))
    if isinstance(val, (dict, list)):
        print(json.dumps(val, ensure_ascii=False, indent=1)[:6000])
    else:
        print(val)
