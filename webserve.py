# -*- coding: utf-8 -*-
"""网页端：给 iPad / 手机浏览器看的座舱页面（后台 HTTP 服务）

为什么要单独写一套：
  iPad mini 1 是 iOS 9 的 Safari，没有 fetch / 没有 ES6 大半特性 / 没有 CSS grid，
  GES2953 那种直接嵌字体 + ES2020 的单页在它上面白屏。所以这里只做三件事：
    1. 吐一个纯 ES5 + 老 CSS（绝对定位）的静态页；
    2. 每 400ms 给一份 2KB 左右的 JSON（数据由桌面版在 GUI 线程里算好，这里只读）；
    3. 收 POST 指令（切页 / 锁页 / 刷率 / 驻留）丢进队列，桌面版下一帧执行。

用法（桌面版会自动调 start()，也可以单独跑：python webserve.py --mock）：
    from webserve import start, lan_ip
    start(8021)            # 返回 ThreadingHTTPServer
    print(lan_ip())
"""

import json
import os
import re
import socket
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, parse_qs, urlparse

_RE_NUM = re.compile(r"^[-\d.,\s%]+$")
_RE_NUM2 = re.compile(r"^[-\d.,\s]+\s*[A-Za-z%\/]+$")
_RE_TOK = re.compile(r"%{1,2}[A-Z][A-Z0-9]*%{1,2}")
_RE_UNIT = re.compile(r"^([-\d.,\s]*\d[-\d.,\s]*)\s*([A-Za-z%][\w%\/().\s]*)$")


def _ann_kind(s):
    """告示牌等级 → 灯的颜色：正常绿，次闪/次亮黄，主闪/主亮红（闪的加 blink）"""
    s = str(s or "")
    if "主闪" in s:
        return "bad blink"
    if "主亮" in s:
        return "bad"
    if "次闪" in s:
        return "warn blink"
    if "次亮" in s:
        return "warn"
    if "正常" in s:
        return "ok"
    return "dim"


def _num_unit(s):
    """'336 km/h' → ('336', 'km/h')；纯数字没单位 → (本身, '')；不是数值 → (None, '')"""
    s = str(s or "").strip()
    m = _RE_UNIT.match(s)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    if _RE_NUM.match(s):
        return s, ""
    return None, ""


def _pct(lab, s):
    """名字里带 %、值是 0~100 的数字 → 返回整数（用来画进度条），否则 None"""
    if "%" not in str(lab) and "％" not in str(lab) and "%" not in str(s):
        return None
    t = str(s).replace("%", "").replace("％", "").replace(",", "").strip()
    try:
        x = float(t)
    except (TypeError, ValueError):
        return None
    if x < 0 or x > 100:
        return None
    return int(round(x))


def _why(s):
    """切页原因：把内部的「默认」说人话"""
    s = str(s or "").strip()
    if s in ("", "默认"):
        return "没命中任何条件（兜底页）" if s else ""
    return s


def _e(x):
    """HTML 转义：无 JS 版整页都是服务端拼的，必须转义"""
    s = "" if x is None else str(x)
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))

if getattr(sys, "frozen", False):
    ROOT = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
else:
    ROOT = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ROOT, "web")

_LOCK = threading.Lock()
QUEUE = deque(maxlen=64)          # 网页发来的指令，等桌面版来取
STATE = {"get": None, "meta": None, "frame": None}   # 桌面版挂进来的取数函数


class _Handler(BaseHTTPRequestHandler):
    server_version = "SCWeb/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):        # 别刷屏
        pass

    # ---------------- 基础 ----------------
    def _read_body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            n = 0
        if n <= 0 or n > 65536:
            return b""
        return self.rfile.read(n)

    def _send(self, code, data, ctype):
        if isinstance(data, str):
            data = data.encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
            self.send_header("X-UA-Compatible", "IE=edge")
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    # ---------------- 路由 ----------------
    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self._page()
        if path == "/api/state":
            fn = STATE.get("get")
            try:
                st = fn() if fn else {"ok": 0}
            except Exception as e:                      # 页面永远不该因为后端咳嗽而白屏
                st = {"ok": 0, "err": str(e)}
            return self._send(200, json.dumps(st, ensure_ascii=False),
                              "application/json; charset=utf-8")
        if path == "/api/frame":
            fn = STATE.get("frame")
            try:
                fr = fn() if fn else {"h": ""}
            except Exception as e:
                fr = {"h": "", "err": str(e)}
            return self._send(200, json.dumps(fr), "application/json; charset=utf-8")
        if path == "/api/meta":
            fn = STATE.get("meta")
            try:
                mt = fn() if fn else {}
            except Exception as e:
                mt = {"err": str(e)}
            return self._send(200, json.dumps(mt, ensure_ascii=False),
                              "application/json; charset=utf-8")
        if path in ("/favicon.ico", "/apple-touch-icon.png"):
            return self._send(204, b"", "image/png")
        if path == "/lite":                     # 纯服务端渲染，不需要任何 JS
            return self._lite(urlparse(self.path).query)
        if path == "/lt":                       # 无 JS 版的开关 / 动作入口
            return self._lt(urlparse(self.path).query)
        if path == "/a":                        # 无 JS 时的动作按钮：普通链接
            q = parse_qs(urlparse(self.path).query)
            name = (q.get("n") or [""])[0].strip()
            try:
                hold = max(0, min(10000, int((q.get("h") or ["0"])[0])))
            except ValueError:
                hold = 0
            if name:
                try:
                    base = float(((self._call("get") or {}).get("act") or {}).get("at") or 0)
                except Exception:                 # noqa: BLE001
                    base = 0.0
                with _LOCK:
                    QUEUE.append({"a": "game", "n": name, "h": hold})
                # 等游戏回执：最多 4 秒，拿到结果再回页面，这样翻回来就能看到成败
                t0 = time.time()
                while time.time() - t0 < 4.0:
                    a = ((self._call("get") or {}).get("act") or {})
                    if a and not a.get("pend") and float(a.get("at") or 0) > base:
                        break
                    time.sleep(0.15)
            return self._redirect("/")
        if path == "/p":                        # 无 JS 时的锁页开关
            q = parse_qs(urlparse(self.path).query)
            try:
                want = int((q.get("v") or ["0"])[0])
            except (TypeError, ValueError):
                want = 0
            with _LOCK:
                QUEUE.append({"a": "pin", "v": 1 if want else 0})
            return self._redirect("/")
        return self._send(404, "not found", "text/plain; charset=utf-8")

    # ------------------------------------------------ 无 JS 版（服务端渲染）
    def _snap(self):
        st, mt = {}, {}
        try:
            st = self._call("get") or {}
        except Exception:
            st = {}
        try:
            mt = self._call("meta") or {}
        except Exception:
            mt = {}
        return st, mt

    def _call(self, key):
        fn = STATE.get(key)
        return fn() if fn else {}

    def _lt(self, query):
        """无 JS 版唯一还留着的交互：?act=动作名（按钮下发到游戏）"""
        q = parse_qs(query)
        one = lambda k: (q.get(k) or [""])[0]
        st, mt = self._snap()
        act = one("act")
        if act:
            try:
                hold = max(0, min(10000, int(one("h") or 0)))
            except ValueError:
                hold = 0
            try:
                base = float((st.get("act") or {}).get("at") or 0)
            except (TypeError, ValueError):
                base = 0.0
            with _LOCK:
                QUEUE.append({"a": "game", "n": act, "h": hold})
            # 等最多 2 秒：拿不到就算了，页面每秒自刷新也会补上
            t0 = time.time()
            while time.time() - t0 < 2.0:
                a2 = (self._call("get") or {}).get("act") or {}
                try:
                    if a2 and not a2.get("pend") and float(a2.get("at") or 0) > base:
                        break
                except (TypeError, ValueError):
                    break
                time.sleep(0.12)
            return self._redirect("/lite")
        return self._redirect("/lite")

    def _lite(self, query):
        q = parse_qs(query)
        edit = False        # 网页端不再有编辑：配置都在桌面程序里改
        st, mt = self._snap()
        web = st.get("web") or {}
        show = web.get("show") or []
        btns = web.get("btns") or []
        val = st.get("v") or {}
        fld = mt.get("fld") or []
        acts = mt.get("acts") or []
        name_of = {}
        for it in fld:
            try:
                name_of[it[0]] = it[1]
            except (IndexError, TypeError):
                pass
        # 动作 id -> 官方名字：按钮上永远显示「这个名字对应的真实动作」，
        # 免得配置里存着旧名字、点下去却是另一个功能（名实不符）
        act_lab = {}
        for a in acts:
            try:
                act_lab[str(a.get("n") or "")] = str(a.get("l") or "")
            except AttributeError:
                pass

        ok = st.get("ok")
        stale = st.get("stale")
        age = st.get("age") or 0
        src = st.get("src") or ""
        pg = st.get("pg") or {}
        actr = st.get("act") or {}
        demo = ("演示" in src) or ("等待" in src)
        dot = "#00eebc" if (ok and not stale and not demo) else ("#ffc95b" if ok or stale else "#ff4649")
        if ok and demo:
            conn = "%s · 灯不跟游戏走（%s）" % (src, st.get("srcmsg") or "没连上游戏")
        elif ok:
            conn = "%s · %s ms%s" % (src or "数据", age, (" · %sHz" % st.get("hz")) if st.get("hz") else "")
        else:
            conn = "上位机没在出数（网页服务在）"

        h = []
        h.append("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">")
        h.append("<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">")
        h.append("<meta http-equiv=\"Cache-Control\" content=\"no-store, no-cache, must-revalidate, max-age=0\">")
        if not edit:
            h.append("<meta http-equiv=\"refresh\" content=\"1\">")   # 没有 JS 就靠它每秒重取一次
        h.append("<title>SC COCKPIT 无脚本版</title><style>")
        h.append("""
*{box-sizing:border-box}
html,body{margin:0;background:#050810;color:#b0cfe5;
  font-family:"Helvetica Neue",Helvetica,Arial,"PingFang SC","Heiti SC",sans-serif;
  -webkit-text-size-adjust:100%}
.hd{height:54px;background:#080c14;border-bottom:1px solid #16222f;padding:6px 12px;position:relative}
.hd b{font-size:11px;letter-spacing:3px;color:#4d5868;font-weight:normal}
.hd b i{color:#00eebc;font-style:normal}
.st{margin-top:5px;font-size:13px;color:#8c9baa}
.st em{display:inline-block;width:8px;height:8px;margin-right:6px;background:#4d5868}
.pg{position:absolute;right:12px;top:34px;font-size:12px;color:#ffc95b;white-space:nowrap;
  max-width:62%;overflow:hidden}
.wrap{padding:4px}
.card{float:left;width:23.5%;height:148px;margin:0.5%;border:1px solid #182534;
  position:relative;overflow:hidden;background:#0a0f18;
  background-image:-webkit-linear-gradient(top,#0c141f 0%,#0a0f18 55%,#070c13 100%);
  background-image:linear-gradient(180deg,#0c141f 0%,#0a0f18 55%,#070c13 100%)}
.card .k{position:absolute;left:0;top:9px;width:100%;text-align:center;font-size:12px;
  line-height:15px;letter-spacing:1px;color:#8ba0b5;white-space:nowrap;overflow:hidden}
.card .v{position:absolute;left:4px;right:4px;bottom:14px;font-size:36px;line-height:1;text-align:center;
  font-weight:bold;color:#eaf6fb;white-space:nowrap;overflow:hidden;letter-spacing:-1px;
  font-family:"DIN Alternate","Helvetica Neue",Helvetica,Arial,sans-serif}
.card .v .u{font-size:.38em;font-weight:normal;color:#8ba0b5;letter-spacing:0;margin-left:4px}
.card .v.t{color:#ffc95b;font-size:22px;letter-spacing:0}
/* 百分比卡片：数字上移 + 一条进度条 */
.card .bar{display:none}
.card.pct .v{top:42px;bottom:auto;font-size:36px}
.card.pct .v .u{font-size:.45em;margin-left:2px;color:#c8dbe8}
.card.pct .bar{display:block;position:absolute;left:20px;right:20px;bottom:28px;height:11px;
  border-radius:6px;background:#101923;border:1px solid #1b2836;box-sizing:border-box;
  padding:2px;overflow:hidden}
.card.pct .bar b{display:block;height:5px;border-radius:3px;
  background-image:-webkit-linear-gradient(left,#00c9a3 0%,#42ffd6 100%);
  background-image:linear-gradient(90deg,#00c9a3 0%,#42ffd6 100%)}
.card.pct.low .bar b{background:#ffc95b;background-image:none}
.card.pct.crit .bar b{background:#ff4649;background-image:none}
.card.pct.low .v{color:#ffc95b}
.card.pct.crit .v{color:#ff8b8e}
/* 动作回执条（不弹框，贴在按钮下面） */
.act{margin:6px;padding:8px 10px;font-size:13px;line-height:19px;color:#8c9baa;
  background:#0a0f18;border:1px solid #182534;border-left:3px solid #25384a}
.act.ok{color:#22f7c6;border-left-color:#00eebc}
.act.w{color:#ffc95b;border-left-color:#ffc95b}
.act.e{color:#ff8b8e;border-left-color:#ff4649;background:#160a0d;border-color:#3a1417}
.act a{color:#00eebc;text-decoration:none;border-bottom:1px solid #00eebc;white-space:nowrap}
/* 告示牌卡片 = 一颗大灯（灯居中、字在灯下） */
.card .lp{display:none}
.card.lamp .lp{display:block;position:absolute;left:50%;top:26px;margin-left:-32px;
  width:64px;height:64px;border-radius:34px;background:#101822;border:2px solid #26343f;
  box-sizing:border-box}
.card.lamp .v{left:0;right:0;bottom:9px;font-size:17px;letter-spacing:0}
.card.lamp.ok{border-color:#12544a}
.card.lamp.ok .lp{background:#00eebc;border-color:#42ffd6;box-shadow:0 0 16px rgba(0,238,188,.8),
  inset 0 0 10px rgba(255,255,255,.45)}
.card.lamp.ok .v{color:#22f7c6}
.card.lamp.dim .lp{background:#141d27;border-color:#283543}
.card.lamp.dim .v{color:#6f8298}
.card.lamp.warn{border-color:#4d3a20}
.card.lamp.warn .lp{background:#ffc95b;border-color:#ffe0a3;box-shadow:0 0 14px rgba(255,201,91,.8),
  inset 0 0 9px rgba(255,255,255,.4)}
.card.lamp.warn .v{color:#ffc95b}
.card.lamp.bad{background-image:none;background:#160a0d;border-color:#6d2226}
.card.lamp.bad .lp{background:#ff4649;border-color:#ffb3b4;box-shadow:0 0 18px rgba(255,70,73,.9),
  inset 0 0 9px rgba(255,255,255,.4)}
.card.lamp.bad .v{color:#ff8b8e}
.card.lamp.blink .lp{-webkit-animation:ab .45s steps(2,end) infinite;animation:ab .45s steps(2,end) infinite}
@-webkit-keyframes ab{0%{opacity:1}50%{opacity:.08}100%{opacity:1}}
@keyframes ab{0%{opacity:1}50%{opacity:.08}100%{opacity:1}}
.clr{clear:both;height:0;overflow:hidden}
a.btn{float:left;width:23.5%;height:58px;margin:0.5%;background:#0d141e;border:1px solid #1b2a38;
  color:#cfe3ee;text-decoration:none;position:relative;overflow:hidden}
a.btn span{position:absolute;left:12px;top:9px;right:26px;font-size:15px;white-space:nowrap;overflow:hidden}
a.btn small{position:absolute;left:12px;bottom:7px;font-size:10px;letter-spacing:1px;color:#4d5868}
a.btn i{position:absolute;right:10px;top:10px;width:10px;height:10px;border-radius:5px;
  background:#1b2532;border:1px solid #26333f;box-sizing:border-box}
a.btn i.on{background:#00eebc;border-color:#00eebc;box-shadow:0 0 7px #00eebc}
a.btn i.off{background:#ffc95b;border-color:#ffc95b;box-shadow:0 0 6px rgba(255,201,91,.7)}
a.btn i.err{background:#ff4649;border-color:#ff4649;box-shadow:0 0 7px #ff4649}
a.btn i.busy{background:#7ee7ff;border-color:#7ee7ff;
  -webkit-animation:bl .5s steps(2,end) infinite;animation:bl .5s steps(2,end) infinite}
@-webkit-keyframes bl{0%{opacity:1}50%{opacity:.15}100%{opacity:1}}
@keyframes bl{0%{opacity:1}50%{opacity:.15}100%{opacity:1}}
a.btn:active{background:#0d2b28;border-color:#00eebc}
.ft{position:fixed;left:0;bottom:0;width:100%;height:46px;background:#080c14;border-top:1px solid #16222f;
  padding:0 8px;line-height:46px;font-size:12px;color:#7d93a8}
.ft a{float:right;margin:6px 0 0 8px;padding:0 14px;height:34px;line-height:34px;font-size:14px;
  background:#0d141e;border:1px solid #1b2a38;color:#cfe3ee;text-decoration:none}
a.row{display:block;width:48.5%;float:left;margin:0.4%;height:42px;line-height:42px;padding:0 10px;
  background:#0a0f18;border:1px solid #16222f;color:#b0cfe5;text-decoration:none;font-size:14px;
  white-space:nowrap;overflow:hidden}
a.row.on{background:#0c2422;border-color:#00eebc;color:#eaf6fb}
a.row s{float:right;text-decoration:none;font-size:11px;color:#4d5868}
a.row.on s{color:#00eebc}
.g{clear:both;font-size:11px;letter-spacing:2px;color:#00eebc;padding:10px 4px 4px 4px}
.g.y{color:#ffc95b}
.arow{display:block;margin:5px 3px;padding:6px 10px;background:#0a0f18;border:1px solid #1b2a38;
  text-decoration:none;color:#cfe3ee;font-size:15px;line-height:20px}
.arow s{display:block;text-decoration:none;font-size:11px;color:#6f8298;letter-spacing:0;
  white-space:nowrap;overflow:hidden}
.pad{height:56px}
/* 编辑页一行：↑ ↓ 名字 × （无嵌套链接，老 Safari 也点得动） */
.er{position:relative;margin:5px 3px;padding:5px 44px 6px 84px;min-height:50px;
  background:#0a0f18;border:1px solid #1b2a38}
.er.on{border-color:#00eebc;background:#0c2422}
.er.pg{padding-right:82px}
.er .nm{display:block;font-size:15px;line-height:20px;color:#eaf6fb;text-decoration:none;
  white-space:nowrap;overflow:hidden}
.er s{display:block;font-size:10px;line-height:14px;color:#6f8298;text-decoration:none;
  white-space:nowrap;overflow:hidden;letter-spacing:0}
.er .mv{position:absolute;top:7px;left:6px;width:32px;height:30px;line-height:30px;text-align:center;
  font-size:15px;color:#cfe3ee;background:#0d141e;border:1px solid #223243;text-decoration:none}
.er .mv.b{left:42px}
.er .dl{position:absolute;right:6px;top:7px;width:32px;height:30px;line-height:30px;text-align:center;
  font-size:17px;color:#ff8b8e;background:#160a0d;border:1px solid #3a1417;text-decoration:none}
.er .dl.cp{right:44px;color:#00eebc;background:#0c2422;border-color:#12544a;font-size:15px}
.fm{margin:6px 3px;padding:8px;background:#080c14;border:1px solid #1b2a38}
.fm .fl{margin:7px 0;font-size:12px;color:#8c9baa;line-height:20px}
.fm .ti{width:130px;height:32px;font-size:15px;padding:0 6px;background:#0d141e;
  border:1px solid #223243;color:#eaf6fb;box-sizing:border-box}
.fm .ti.s{width:74px}
.fm .se{width:100%;height:34px;font-size:13px;background:#0d141e;border:1px solid #223243;color:#eaf6fb}
.fm .sb{width:100%;height:38px;font-size:15px;background:#0c2422;border:1px solid #00eebc;
  color:#00eebc;box-sizing:border-box}
/* 页头下面这条：自动切页开关 + 页签 */
.pgs{background:#080c14;border-bottom:1px solid #16222f;padding:5px 8px 7px 8px}
.pgs .r{font-size:12px;line-height:22px;color:#8c9baa;white-space:nowrap;overflow:hidden}
.pgs .r b{color:#00eebc;font-weight:normal}
.pgs .r b.off{color:#ffc95b}
.pgs .r a{float:right;margin-left:6px;padding:0 9px;height:22px;line-height:22px;font-size:12px;
  border:1px solid #1b2a38;color:#9fb4c6;text-decoration:none}
.pgs .r a.on{background:#0d2b28;border-color:#00eebc;color:#00eebc}
.pgc{display:inline-block;margin:5px 5px 0 0;padding:0 9px;height:25px;line-height:25px;
  font-size:12px;background:#0d141e;border:1px solid #1b2a38;color:#9fb4c6;text-decoration:none}
.pgc.on{background:#0c2422;border-color:#00eebc;color:#eaf6fb}
""")
        h.append("</style></head><body>")
        # 页头右边：只显示网页自己现在哪一页、为什么切过来（网页页和 ESP 屏幕的页各管各的）
        pgtxt = ""
        wpg = {"i": web.get("i") or 0, "n": web.get("n") or 0,
               "name": web.get("name") or "", "why": web.get("why") or ""}
        if wpg.get("n"):
            pgtxt = "PAGE %d/%d · %s" % (wpg["i"] + 1, wpg["n"], wpg["name"])
            _wy = str(wpg.get("why") or "")
            if _wy == "锁页":
                pgtxt += " · 锁页"
            elif _wy:
                pgtxt += " · 自动：" + _why(_wy)
        h.append('<div class="hd"><b><i>◤</i> SC COCKPIT · 无脚本版</b>'
                 '<div class="st"><em style="background:%s"></em>%s</div>'
                 '<div class="pg">%s</div></div>' % (dot, _e(conn), _e(pgtxt)))
        h.append('<div class="wrap">')
        if not edit:
            for k in show[:8]:
                v = val.get(k, "—")
                s = str(v)
                kname = name_of.get(k, k)
                if k.startswith("ann_"):
                    h.append('<div class="card lamp %s"><i class="lp"></i>'
                             '<div class="k">%s</div><div class="v">%s</div></div>'
                             % (_ann_kind(s), _e(kname), _e(s)))
                    continue
                pc = _pct(kname, s)
                if pc is not None:                      # 百分比字段：数字 + 进度条
                    lvl = " crit" if pc < 30 else (" low" if pc < 60 else "")
                    h.append('<div class="card pct%s"><div class="k">%s</div>'
                             '<div class="v"><b>%d</b><span class="u">%%</span></div>'
                             '<div class="bar"><b style="width:%d%%"></b></div></div>'
                             % (lvl, _e(kname), pc, pc))
                    continue
                num, unit = _num_unit(s)
                if num is not None:
                    body = ('<b>%s</b><span class="u">%s</span>' % (_e(num), _e(unit))
                            if unit else '<b>%s</b>' % _e(num))
                    cls = "v"
                else:
                    body = _e(s)
                    cls = "v t"
                h.append('<div class="card"><div class="k">%s</div><div class="%s">%s</div></div>'
                         % (_e(name_of.get(k, k)), cls, body))
            h.append('<div class="clr"></div>')
            bs = st.get("bs") or {}
            bl = st.get("bl") or {}
            for bt in btns[:12]:
                nm = bt.get("n") or ""
                try:
                    led = int(bs.get(nm, -1))
                except (TypeError, ValueError):
                    led = -1
                if nm and nm == (actr.get("n") or "") and actr.get("msg"):
                    led = 2 if not actr.get("ok") else (led if led in (0, 1) else 1)
                if nm and bl.get(nm):
                    lcls, lt = " busy", "动作中…"
                else:
                    lcls = "" if led < 0 else (" on" if led == 1 else (" off" if led == 0 else " err"))
                    lt = ("当前：开" if led == 1 else ("当前：关" if led == 0 else
                          ("没发出去" if led == 2 else "点按执行")))
                h.append('<a class="btn" href="/lt?act=%s"><i class="%s"></i><span>%s</span><small>%s</small></a>'
                         % (quote(nm), lcls.strip(),
                            _e(act_lab.get(nm) or bt.get("l") or nm), lt))
            h.append('<div class="clr"></div>')
            amsg = str(actr.get("msg") or "")
            aok = actr.get("ok")
            try:
                aage = time.time() - float(actr.get("at") or 0)
            except (TypeError, ValueError):
                aage = 9e9
            show_act = bool(amsg) and aage < (8 if aok else 30)
            if show_act:
                cls = "ok" if aok else ("e" if aage < 30 else "w")
                hint = ""
                if ("NAV" in amsg or "SCM" in amsg) and not aok:
                    hint = ' <a href="/lt?act=v_master_mode_set_nav">→ 先切到 NAV</a>'
                h.append('<div class="act %s">%s%s</div>' % (cls, _e(amsg), hint))
            h.append('<div class="pad"></div></div>')
            h.append('<div class="ft">%s</div>' % _e(
                "点按钮下发到游戏，结果显示在按钮上方" if btns else
                "还没配按钮：到电脑上「网页端（iPad）」页签里勾动作"))
        # 编辑功能已全部搬到桌面版：网页只做「看」和「按」，不再改配置

        h.append("</body></html>")
        return self._send(200, "".join(h), "text/html; charset=utf-8")

    def _redirect(self, to):
        try:
            self.send_response(303)
            self.send_header("Location", to)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_POST(self):
        path = self.path.split("?")[0]
        if path != "/api/act":
            return self._send(404, "{}", "application/json")
        raw = self._read_body()
        try:
            cmd = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(cmd, dict):
                raise ValueError("bad")
        except Exception:
            return self._send(400, '{"ok":0}', "application/json; charset=utf-8")
        with _LOCK:
            QUEUE.append(cmd)
        return self._send(200, '{"ok":1}', "application/json; charset=utf-8")

    def _page(self):
        fp = os.path.join(WEB, "index.html")
        try:
            with open(fp, "rb") as f:
                body = f.read().decode("utf-8")
        except OSError as e:
            return self._send(500, "找不到 web/index.html：%s" % e, "text/plain; charset=utf-8")
        try:
            body = _render(body)
        except Exception:
            pass                                    # 渲染挂了也要能把页面送出去
        return self._send(200, body, "text/html; charset=utf-8")


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _is_num(s):
    s = str(s)
    return bool(_RE_NUM.match(s)) or bool(_RE_NUM2.match(s))


def _fs(s):
    n = len(str(s))
    return 26 if n > 11 else (34 if n > 7 else 44)


def _short(n):
    n = str(n)
    if n.startswith("v_"):
        n = n[2:]
    return n.replace("_", " ")


def _lab_short(s):
    """把「外部灯光 开/关」这种尾巴去掉，只留动作对象，读起来不别扭"""
    s = str(s or "")
    for suf in (" 开/关", " 收/放", " 锁定/自由", " 启动/取消", " 锁定/解锁",
                " 开/关（倒置）", "（倒置）", " 切换"):
        s = s.replace(suf, "")
    return s


def _render(html):
    """把服务器手里的最新数据直接写进 HTML —— 这样即使浏览器禁了 JS 也能看到数据"""
    st = {}
    fld = []
    try:
        fn = STATE.get("get")
        st = fn() if fn else {}
    except Exception:
        st = {}
    try:
        mfn = STATE.get("meta")
        mt = mfn() if mfn else {}
        fld = mt.get("fld") or []
    except Exception:
        fld = []

    web = st.get("web") or {}
    show = web.get("show") or []
    btns = web.get("btns") or []
    vals = st.get("v") or {}
    blab = {}
    try:
        for a in (mt.get("acts") or []):
            blab[str(a.get("n") or "")] = str(a.get("l") or "")
    except Exception:
        blab = {}
    lab = {}
    for it in fld:
        try:
            lab[it[0]] = it[1]
        except (IndexError, TypeError):
            pass

    ok, stale, age = st.get("ok"), st.get("stale"), st.get("age") or 0
    src = st.get("src") or ""
    hz = st.get("hz")
    demo = ("演示" in src) or ("等待" in src)
    if not ok:
        conn, dot = "网页服务在，但上位机没开机 · %s" % src, "#ffc95b"
    elif stale:
        conn, dot = "数据停了 %s ms · %s" % (age, src), "#ffc95b"
    elif demo:
        conn, dot = "%s · 灯不跟游戏走（%s）" % (src, st.get("srcmsg") or "没连上游戏"), "#ffc95b"
    else:
        conn, dot = "%s · %s ms%s" % (src or "数据", age, (" · %sHz" % hz) if hz else ""), "#00eebc"

    pg = {"i": web.get("i") or 0, "n": web.get("n") or 0,
          "name": web.get("name") or "", "why": web.get("why") or ""}
    if pg.get("n"):
        page = "PAGE %s/%s · %s" % (pg["i"] + 1, pg["n"], pg.get("name") or "")
        _wy = str(pg.get("why") or "")
        if _wy == "锁页":
            page += " · 锁页"
        elif _wy:
            page += " · 自动：" + _why(_wy)
    else:
        page = ""

    out = {"CONN": _esc(conn), "DOT": dot, "PAGE": _esc(page)}

    act = st.get("act") or {}
    try:
        act_age = time.time() - float(act.get("at") or 0)
    except (TypeError, ValueError):
        act_age = 9e9
    act_name = str(act.get("n") or "")
    act_lab = str(act.get("l") or act_name)

    for i in range(8):
        if i < len(show):
            key = show[i]
            val = vals.get(key)
            val = "—" if val in (None, "") else str(val)
            kname = lab.get(key) or key
            pc = _pct(kname, val)
            if str(key).startswith("ann_"):
                cls = " lamp " + _ann_kind(val)
            elif pc is not None:
                cls = " pct" + ("" if pc >= 60 else (" low" if pc >= 30 else " crit"))
            else:
                cls = ""
            out["S%d" % i] = cls
            out["K%d" % i] = _esc(kname.upper())
            out["V%d" % i] = _esc(val)
            out["C%d" % i] = "" if _is_num(val) else " txt"
            out["F%d" % i] = str(_fs(val))
            out["W%d" % i] = ("%d%%" % pc) if pc is not None else "0%"
        else:
            out["S%d" % i] = " off"
            out["K%d" % i] = ""
            out["V%d" % i] = ""
            out["C%d" % i] = ""
            out["F%d" % i] = "44"
            out["W%d" % i] = "0%"

    act_name = str(act.get("n") or "")
    lab = _lab_short(act_lab)
    bstate = st.get("bs") or {}
    bbusy = st.get("bl") or {}
    for i in range(12):
        if i < len(btns):
            b = btns[i]
            name = b.get("n") or ""
            try:
                led = int(bstate.get(name, -1))
            except (TypeError, ValueError):
                led = -1
            busy = bool(name and bbusy.get(name))
            fresh = bool(name and name == act_name and act_age < 6.0 and act.get("msg"))
            if fresh:
                led = 2 if not act.get("ok") else (led if led in (0, 1) else 1)
            if busy:
                out["LED%d" % i] = " busy"
                st_txt = "动作中…"
            else:
                out["LED%d" % i] = "" if led < 0 else (" on" if led == 1 else (" off" if led == 0 else " err"))
                if fresh:
                    st_txt = "✓ 刚执行" if act.get("ok") else "✗ 失败"
                elif led == 1:
                    st_txt = "当前：开"
                elif led == 0:
                    st_txt = "当前：关"
                elif led == 2:
                    st_txt = "没发出去"
                else:
                    st_txt = "点按执行"
            out["TS%d" % i] = st_txt
            out["B%d" % i] = ""
            out["L%d" % i] = _esc(blab.get(name) or b.get("l") or _short(name))
            out["N%d" % i] = _esc(name)
            out["H%d" % i] = "/a?n=" + quote(name)
        else:
            out["B%d" % i] = " off"
            out["LED%d" % i] = ""
            out["TS%d" % i] = ""
            out["L%d" % i] = ""
            out["N%d" % i] = ""
            out["H%d" % i] = "#"

    out["MSG"] = _esc(act.get("msg") or
                      "点按钮下发到游戏，成败会在这里显示（本页每秒自刷新）")
    out["MSGCLS"] = "" if act.get("ok") else ("w" if act.get("msg") else "")
    lock = st.get("lock")
    out["LOCKTXT"] = "已锁页" if lock else "锁页"
    out["LOCKNEXT"] = "0" if lock else "1"

    for k, v in out.items():
        html = html.replace("%%" + k + "%%", v)
    return _RE_TOK.sub("", html)


# ---------------------------------------------------------------- 对外接口
def state_source(state_fn=None, frame_fn=None, meta_fn=None):
    """桌面版把「取数据」「取点阵」「取编辑用清单」几个函数挂进来"""
    STATE["get"] = state_fn
    STATE["frame"] = frame_fn
    STATE["meta"] = meta_fn


def take():
    """桌面版每帧调用：取走网页发来的指令"""
    out = []
    with _LOCK:
        while QUEUE:
            out.append(QUEUE.popleft())
    return out


def _candidates():
    """把本机所有 IPv4 收出来（后面按「像不像局域网地址」排序）"""
    out = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in out:
                out.append(ip)
    except OSError:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))          # 注意：开了 Clash/VPN 时这里会拿到 198.18.x.x
        ip = s.getsockname()[0]
        if ip not in out:
            out.append(ip)
    except OSError:
        pass
    finally:
        s.close()
    return out


def _rank(ip):
    """越小越可能是 iPad 该连的那个地址"""
    if ip.startswith("192.168."):
        return 0
    if ip.startswith("10."):
        return 1
    o = ip.split(".")
    try:
        if o[0] == "172" and 16 <= int(o[1]) <= 31:
            return 2
    except (IndexError, ValueError):
        pass
    if ip.startswith(("127.", "169.254.", "0.")):
        return 9
    if ip.startswith("198.18.") or ip.startswith("198.19."):   # Clash TUN 的假地址
        return 8
    return 5


def lan_ip():
    """本机在局域网里的地址（给 iPad 输的）：优先 192.168.x，避开 Clash 的 198.18.x"""
    cand = _candidates()
    if not cand:
        return "127.0.0.1"
    cand.sort(key=_rank)
    return cand[0]


def start(port=8021, host="0.0.0.0"):
    srv = ThreadingHTTPServer((host, int(port)), _Handler)
    srv.daemon_threads = True
    th = threading.Thread(target=srv.serve_forever,
                          kwargs={"poll_interval": 0.3}, daemon=True)
    th.start()
    return srv


# ---------------------------------------------------------------- 单独跑（调试用）
def _demo():
    import time
    import studio

    if "--mock" in sys.argv:
        threading.Thread(target=studio.mock_worker, daemon=True).start()

    def st():
        d, at = studio.STORE.get()
        age = int((time.monotonic() - at) * 1000) if at else 0
        vals = studio.values(d)
        pages = studio.CFG["pages"]
        i = studio.PG["idx"]
        return {"ok": 1, "age": age, "pages": [p.get("name") or "" for p in pages],
                "pg": {"i": i, "n": len(pages)}, "v": vals}

    state_source(st, None)
    port = 8021
    for a in sys.argv:
        if a.isdigit():
            port = int(a)
    start(port)
    print("http://%s:%d/" % (lan_ip(), port))
    while True:
        time.sleep(1)


if __name__ == "__main__":
    _demo()
