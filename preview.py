#!/usr/bin/env python
"""
OLED 模拟屏 —— 浏览器里看固件结果，不需要板子和屏幕。

服务器只做两件事：
  GET /            返回单页 HTML（canvas 1:1 画 128x64/128x32，CSS 4 倍 pixelated 放大）
  GET /api/state   返回当前遥测 JSON（页面 10Hz 轮询）

页面里的分页/格式化逻辑是 esp32_oled.ino 的等价实现，所以看到的就是固件会显示的样子。
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = None
MODE_GETTER = lambda: "live"          # noqa: E731


def _payload():
    d, at = STATE.get()
    import time as _t
    age_ms = int((_t.monotonic() - at) * 1000) if d else -1
    stale = d is None or age_ms > 2000
    return json.dumps({
        "mode": MODE_GETTER(),
        "stale": stale,
        "age_ms": age_ms,
        "d": d or {},
    })


PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SC Telemetry · OLED 模拟屏</title>
<style>
  :root{
    --bg:#0b0e13; --panel:#121821; --line:#1e2733; --txt:#c8d3e0;
    --dim:#6b7c92; --live:#3ddc97; --mock:#f0b429; --stale:#ff5c5c;
    --oled:#c9f7ff;
  }
  *{box-sizing:border-box}
  body{margin:0;background:radial-gradient(1200px 600px at 50% -10%,#16202c,#0b0e13 60%);
       color:var(--txt);font:14px/1.5 "Segoe UI",system-ui,sans-serif;min-height:100vh;
       display:flex;align-items:center;justify-content:center;padding:28px}
  .wrap{display:flex;gap:28px;flex-wrap:wrap;align-items:flex-start;justify-content:center}

  /* ---------- 屏幕外壳 ---------- */
  .module{background:linear-gradient(#1b2330,#0e141d);border:1px solid var(--line);
          border-radius:18px;padding:18px 18px 12px;box-shadow:0 24px 60px #0008,inset 0 1px 0 #ffffff0d}
  .bezel{background:#000;border-radius:6px;padding:8px;border:1px solid #0a0f16;
         box-shadow:inset 0 0 26px #000,0 0 0 1px #ffffff08}
  .screen{position:relative;border-radius:2px;overflow:hidden;background:#000}
  canvas{display:block;image-rendering:pixelated;image-rendering:crisp-edges;
         width:512px;height:256px;filter:drop-shadow(0 0 6px #3ad9ff33)}
  canvas.h32{height:128px}
  .glass{position:absolute;inset:0;pointer-events:none;
         background:linear-gradient(150deg,#ffffff0a 0%,#ffffff00 40%,#00000030 100%)}
  .pins{display:flex;justify-content:space-between;margin-top:10px;color:#4a5a6e;
        font:11px ui-monospace,monospace}
  .cap{margin-top:6px;color:var(--dim);font:12px ui-monospace,monospace;text-align:center}

  /* ---------- 右侧面板 ---------- */
  .panel{width:340px;background:var(--panel);border:1px solid var(--line);border-radius:16px;
         padding:16px 18px;box-shadow:0 24px 60px #0006}
  h1{margin:0 0 2px;font-size:15px;letter-spacing:.4px}
  .sub{color:var(--dim);font-size:12px;margin-bottom:14px}
  .row{display:flex;justify-content:space-between;gap:8px;padding:5px 0;border-bottom:1px dashed #ffffff08}
  .row:last-child{border-bottom:0}
  .k{color:var(--dim);font-size:12px}
  .v{font:13px ui-monospace,monospace;color:#e6eef7}
  .pill{display:inline-flex;align-items:center;gap:6px;font:11px ui-monospace,monospace;
        padding:3px 9px;border-radius:999px;border:1px solid #ffffff14;background:#ffffff08}
  .dot{width:7px;height:7px;border-radius:50%;background:var(--dim)}
  .pill.live .dot{background:var(--live);box-shadow:0 0 8px var(--live)}
  .pill.mock .dot{background:var(--mock);box-shadow:0 0 8px var(--mock)}
  .pill.stale .dot{background:var(--stale);box-shadow:0 0 8px var(--stale)}
  .ctrls{display:flex;gap:8px;margin:14px 0 4px;flex-wrap:wrap}
  button{background:#1b2431;color:var(--txt);border:1px solid var(--line);border-radius:9px;
         padding:6px 11px;font:12px inherit;cursor:pointer}
  button:hover{background:#222e3d}
  button.on{background:#1f3a52;border-color:#2f6d95;color:#bfe8ff}
  .foot{margin-top:14px;color:var(--dim);font-size:11px;line-height:1.7}
  code{background:#0d131b;border:1px solid var(--line);border-radius:5px;padding:1px 5px;
       font:11px ui-monospace,monospace;color:#9fd6ff}
  .hint{color:#8ea3bb}
</style>
</head>
<body>
<div class="wrap">

  <div>
    <div class="module">
      <div class="bezel">
        <div class="screen">
          <canvas id="cv" width="128" height="64"></canvas>
          <div class="glass"></div>
        </div>
      </div>
      <div class="pins"><span>GND</span><span>VCC</span><span>SCL</span><span>SDA</span></div>
      <div class="cap" id="cap">SSD1306 128×64 · I2C · 约 4 倍放大</div>
    </div>
  </div>

  <div class="panel">
    <h1>SC Telemetry · OLED 模拟</h1>
    <div class="sub">数据来自 <b>bridge.py</b>，按固件同样的分页与格式渲染</div>

    <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px">
      <span class="pill" id="status"><span class="dot"></span><span id="statusTxt">连接中</span></span>
      <span class="k" id="age"></span>
    </div>

    <div class="row"><span class="k">速度</span><span class="v" id="v_speed">—</span></div>
    <div class="row"><span class="k">高度 / 雷达</span><span class="v" id="v_alt">—</span></div>
    <div class="row"><span class="k">航向 / G</span><span class="v" id="v_hdg">—</span></div>
    <div class="row"><span class="k">护盾 / 船体</span><span class="v" id="v_shield">—</span></div>
    <div class="row"><span class="k">量子</span><span class="v" id="v_qt">—</span></div>
    <div class="row"><span class="k">心率 / FPS / ping</span><span class="v" id="v_sys">—</span></div>
    <div class="row"><span class="k">武器</span><span class="v" id="v_wpn">—</span></div>

    <div class="ctrls">
      <button id="b64" class="on">128×64</button>
      <button id="b32">128×32</button>
      <button id="bpause">锁定本页</button>
      <button id="bprev">‹</button>
      <button id="bnext">›</button>
    </div>
    <div class="k" id="pageTxt" style="margin-top:6px">第 1/4 页 · 自动</div>

    <div class="foot">
      看到 <b>NO DATA</b> 说明桥接没在推数据：<br>
      <code>bridge.py --mock --preview</code> 假数据<br>
      <code>bridge.py --preview</code> 真数据（需口令+游戏）<br>
      <span class="hint">不再按时间轮播：船体&lt;25% 跳护盾、量子校准/跃迁跳量子、ping&gt;120 或 FPS&lt;40 跳系统、
      起落架放下或着陆跳护盾，其余显示飞行。高优先级可立刻抢屏，其它情况最少停 2.5 秒防抖。顶部小字会写当前为什么切到这一页。</span>
    </div>
  </div>

</div>

<script>
(() => {
  const cv = document.getElementById('cv');
  const ctx = cv.getContext('2d', { willReadFrequently: true });
  ctx.imageSmoothingEnabled = false;

  let H = 64;
  let paused = false;
  let manualPage = null;
  let manualUntil = 0;
  let last = { d: {}, stale: true, mode: 'live' };
  let page = 0;
  let t0 = performance.now();
  // 自动翻页状态：curPrio 越小越"该看"，pageSince 用于最短停留
  let curPrio = 99;
  let pageSince = 0;
  let curWhy = '';
  const DWELL = 2500;
  // 调试钩子：?banner=HULL 强制显示反白横幅，?h=32 直接开 128x32
  const QS = new URLSearchParams(location.search);
  const forcedBanner = QS.get('banner');

  // ---------- 格式化（与 .ino 一一对应） ----------
  const p0 = v => v.toFixed(0);
  const p1 = v => v.toFixed(1);
  function fmtDist(m) {
    if (m == null) return '---';
    if (m < 1e3) return p0(m) + ' m';
    if (m < 1e6) return (m / 1e3).toFixed(1) + ' km';
    if (m < 1e9) return (m / 1e6).toFixed(2) + ' Mm';
    return (m / 1e9).toFixed(2) + ' Gm';
  }
  const F = {
    IN_VEHICLE: 1 << 0, LANDED: 1 << 1, GEAR: 1 << 2, VTOL: 1 << 3, SHIELDS: 1 << 4,
    QT_TRAVEL: 1 << 5, BOOST_CRIT: 1 << 6, BOOST_ON: 1 << 7, NAV: 1 << 8, SCM: 1 << 9,
    STEALTH: 1 << 10, WEAPONS: 1 << 11, QT: 1 << 12, LOW_HULL: 1 << 13, HIGH_G: 1 << 14,
  };
  const modeName = f => f & F.NAV ? 'NAV' : f & F.SCM ? 'SCM' : f & F.STEALTH ? 'STL' : '---';

  function buildPage(p, d, stale) {
    const g = (k, dv = 0) => (d[k] == null ? dv : d[k]);
    const flags = g('flags'), qtState = g('qt_state');
    const speed = g('speed'), alt = g('alt');
    let o = { title: '', big: '', unit: '', l1: '', l2: '' };
    const qtNames = { 0: '无', 1: '关闭', 2: '待机', 3: '校准', 4: '跃迁', 5: '冷却' };

    if (p === 0) {
      o.title = '飞行';
      o.big = p0(speed * 3.6);
      o.unit = 'km/h';
      o.l1 = (alt < 0) ? `高---  雷${p0(g('radar_alt'))}`
                       : `高${p0(alt)} 雷${p0(g('radar_alt'))}`;
      o.l2 = `航${p0(g('heading'))} G${p1(g('g'))} 推${p0(g('boost') * 100)}`;
    } else if (p === 1) {
      o.title = '护盾';
      o.big = p0(g('shield') * 100);
      o.unit = '%';
      o.l1 = `船体${p0(g('hull') * 100)}% 推${p0(g('boost') * 100)}%`;
      const gr = (flags & F.GEAR) ? '起落架' : (flags & F.LANDED) ? '落地' : '飞行';
      o.l2 = `${modeName(flags)} ${gr} 心率${p0(g('hr'))}`;
    } else if (p === 2) {
      o.title = '量子';
      o.big = p0(g('qt_spool') * 100);
      o.unit = '%';
      o.l1 = `校准${p0(g('qt_calib') * 100)}% 武器${g('wpn_ready')}/${g('wpn_total')}`;
      if (qtState === 4) o.l2 = `ETA ${p0(g('qt_eta'))}s ${fmtDist(g('qt_dist'))}`;
      else o.l2 = `状态 ${qtNames[qtState] || qtState}`;
    } else {
      o.title = '系统';
      o.big = p0(g('fps'));
      o.unit = 'fps';
      o.l1 = `帧率${p0(g('fps'))} 延迟${p0(g('ping'))}ms`;
      o.l2 = `心率${p0(g('hr'))} 武器${g('wpn_ready')}/${g('wpn_total')}`;
    }
    if (stale) {
      o = { title: '无数据', big: '--', unit: '', l1: '桥接未连上', l2: '查游戏/端口' };
    }
    return o;
  }

  // 自动选页：看玩家状态，不看时间（与固件 pickAutoPage 一一对应）
  function autoPick(d, stale) {
    const f = d.flags || 0;
    if (stale) return { p: 0, prio: 1, why: '无数据' };
    if ((d.hull == null ? 1 : d.hull) < 0.25) return { p: 1, prio: 0, why: '船体告急' };
    if (d.qt_state === 3) return { p: 2, prio: 2, why: '量子校准' };
    if (d.qt_state === 4) return { p: 2, prio: 2, why: '量子跃迁' };
    if ((d.ping || 0) > 120 || (d.fps || 60) < 40) return { p: 3, prio: 3, why: '链路/帧率异常' };
    if (f & (F.GEAR | F.LANDED)) return { p: 1, prio: 4, why: (f & F.GEAR) ? '起落架放下' : '已着陆' };
    return { p: 0, prio: 9, why: '飞行中' };
  }

  function banner(stale) {
    const f = last.d.flags || 0;
    if (stale) return '无数据';
    if (f & F.LOW_HULL) return '船体告急';
    if (f & F.HIGH_G) return 'G 超限';
    if (f & F.BOOST_CRIT) return '燃料耗尽';
    return null;
  }

  // ---------- 5x7 点阵字体 ----------
  // 每个字形 7 行 × 5 列，bit4 是最左列；与 U8g2 5x7 字体的观感一致，
  // 用整像素方块画出来，放大后才像真的 OLED，而不是抗锯齿的网页文字。
  const FONT = {
    ' ': [0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00],
    '0': [0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E],
    '1': [0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E],
    '2': [0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F],
    '3': [0x1F, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0E],
    '4': [0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02],
    '5': [0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E],
    '6': [0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E],
    '7': [0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08],
    '8': [0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E],
    '9': [0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C],
    'A': [0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11],
    'B': [0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E],
    'C': [0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E],
    'D': [0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C],
    'E': [0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F],
    'F': [0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10],
    'G': [0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F],
    'H': [0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11],
    'I': [0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E],
    'J': [0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0C],
    'K': [0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11],
    'L': [0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F],
    'M': [0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11],
    'N': [0x11, 0x11, 0x19, 0x15, 0x13, 0x11, 0x11],
    'O': [0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E],
    'P': [0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10],
    'Q': [0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D],
    'R': [0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11],
    'S': [0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E],
    'T': [0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04],
    'U': [0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E],
    'V': [0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04],
    'W': [0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11],
    'X': [0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11],
    'Y': [0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04],
    'Z': [0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F],
    // 小写：第 2..6 行是小写主体，第 0..1 行留给升部（b/d/h/k/l/t），基线都在第 6 行
    'a': [0x00, 0x00, 0x0E, 0x01, 0x0F, 0x11, 0x0F],
    'b': [0x10, 0x10, 0x1E, 0x11, 0x11, 0x11, 0x1E],
    'c': [0x00, 0x00, 0x0E, 0x11, 0x10, 0x11, 0x0E],
    'd': [0x01, 0x01, 0x0F, 0x11, 0x11, 0x11, 0x0F],
    'e': [0x00, 0x00, 0x0E, 0x11, 0x1F, 0x10, 0x0E],
    'f': [0x06, 0x09, 0x08, 0x1C, 0x08, 0x08, 0x08],
    'g': [0x00, 0x00, 0x0F, 0x11, 0x0F, 0x01, 0x0E],
    'h': [0x10, 0x10, 0x1E, 0x11, 0x11, 0x11, 0x11],
    'i': [0x04, 0x00, 0x0C, 0x04, 0x04, 0x04, 0x0E],
    'j': [0x02, 0x00, 0x06, 0x02, 0x02, 0x12, 0x0C],
    'k': [0x10, 0x10, 0x12, 0x14, 0x18, 0x14, 0x12],
    'l': [0x0C, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E],
    'm': [0x00, 0x00, 0x1A, 0x15, 0x15, 0x11, 0x11],
    'n': [0x00, 0x00, 0x1E, 0x11, 0x11, 0x11, 0x11],
    'o': [0x00, 0x00, 0x0E, 0x11, 0x11, 0x11, 0x0E],
    'p': [0x00, 0x00, 0x1E, 0x11, 0x1E, 0x10, 0x10],
    'q': [0x00, 0x00, 0x0F, 0x11, 0x0F, 0x01, 0x01],
    'r': [0x00, 0x00, 0x16, 0x19, 0x10, 0x10, 0x10],
    's': [0x00, 0x00, 0x0F, 0x10, 0x0E, 0x01, 0x1E],
    't': [0x08, 0x08, 0x1C, 0x08, 0x08, 0x09, 0x06],
    'u': [0x00, 0x00, 0x11, 0x11, 0x11, 0x13, 0x0D],
    'v': [0x00, 0x00, 0x11, 0x11, 0x11, 0x0A, 0x04],
    'w': [0x00, 0x00, 0x11, 0x11, 0x15, 0x15, 0x0A],
    'x': [0x00, 0x00, 0x11, 0x0A, 0x04, 0x0A, 0x11],
    'y': [0x00, 0x00, 0x11, 0x11, 0x0F, 0x01, 0x0E],
    'z': [0x00, 0x00, 0x1F, 0x02, 0x04, 0x08, 0x1F],
    '.': [0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C],
    ',': [0x00, 0x00, 0x00, 0x00, 0x0C, 0x04, 0x08],
    ':': [0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x0C, 0x00],
    '-': [0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00],
    '_': [0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1F],
    '/': [0x01, 0x01, 0x02, 0x04, 0x08, 0x10, 0x10],
    '%': [0x11, 0x13, 0x02, 0x04, 0x08, 0x19, 0x11],
    '+': [0x00, 0x04, 0x04, 0x1F, 0x04, 0x04, 0x00],
    '=': [0x00, 0x00, 0x1F, 0x00, 0x1F, 0x00, 0x00],
    '!': [0x04, 0x04, 0x04, 0x04, 0x04, 0x00, 0x04],
    '?': [0x0E, 0x11, 0x01, 0x02, 0x04, 0x00, 0x04],
    '(': [0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02],
    ')': [0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08],
    '<': [0x02, 0x04, 0x08, 0x10, 0x08, 0x04, 0x02],
    '>': [0x08, 0x04, 0x02, 0x01, 0x02, 0x04, 0x08],
    '*': [0x00, 0x04, 0x15, 0x0E, 0x15, 0x04, 0x00],
    '#': [0x0A, 0x0A, 0x1F, 0x0A, 0x1F, 0x0A, 0x0A],
    '°': [0x0C, 0x12, 0x12, 0x0C, 0x00, 0x00, 0x00],
  };
  const GW = 6;   // 英文字宽 5 + 1 列间距
  const GH = 7;   // 英文高 7 行
  const CW = 12;  // 中文字宽（与固件的 wqy12 一致）

  const isCJK = ch => ch.charCodeAt(0) > 0x2E7F;
  const glyphOf = ch => FONT[ch] || FONT[ch.toUpperCase()] || FONT['?'];

  function drawGlyph(ch, x, y, sc = 1) {
    const g = glyphOf(ch);
    for (let r = 0; r < GH; r++) {
      const bits = g[r];
      if (!bits) continue;
      for (let c = 0; c < 5; c++) {
        if (bits & (0x10 >> c)) ctx.fillRect(x + c * sc, y + r * sc, sc, sc);
      }
    }
  }

  // 纯英文/数字（大字用），y 是字形顶行
  function drawText(s, x, y, sc = 1) {
    s = String(s == null ? '' : s);
    let cx = x;
    for (let i = 0; i < s.length; i++) { drawGlyph(s[i], cx, y, sc); cx += GW * sc; }
    return cx;
  }
  const textW = (s, sc = 1) => String(s == null ? '' : s).length * GW * sc;

  // 中英混排（信息行/标题用），baseY 是基线：英文底边、中文底边都贴这条线
  function drawLine(s, x, baseY, sc = 1) {
    s = String(s == null ? '' : s);
    let cx = x;
    for (const ch of s) {
      if (isCJK(ch)) {
        ctx.font = (12 * sc) + 'px "NSimSun",SimSun,"Microsoft YaHei",sans-serif';
        ctx.textBaseline = 'alphabetic';
        ctx.fillText(ch, cx, baseY);
        cx += CW * sc;
      } else {
        drawGlyph(ch, cx, baseY - GH * sc, sc);
        cx += GW * sc;
      }
    }
    return cx;
  }
  const lineW = (s, sc = 1) => {
    let w = 0;
    for (const ch of String(s == null ? '' : s)) w += isCJK(ch) ? CW * sc : GW * sc;
    return w;
  };
  function drawLineR(s, xRight, baseY, sc = 1) { drawLine(s, xRight - lineW(s, sc), baseY, sc); }

  // 反白横幅：先铺满白块，再用 destination-out 把字"挖"成黑
  function drawBanner(b, y, h, baseY) {
    ctx.fillRect(0, y, 128, h);
    ctx.globalCompositeOperation = 'destination-out';
    drawLine(b, 1, baseY);
    ctx.globalCompositeOperation = 'source-over';
  }

  function draw() {
    const stale = last.stale;
    const d = last.d || {};
    const now = performance.now();
    if (manualPage !== null && now > manualUntil) manualPage = null;
    if (manualPage !== null) {
      page = manualPage;
    } else if (!paused) {
      const a = autoPick(d, stale);
      curWhy = a.why;
      if (a.p !== page && (a.prio < curPrio || now - pageSince >= DWELL)) {
        page = a.p;
        pageSince = now;
      }
      curPrio = a.prio;
    }

    let b = forcedBanner || banner(stale);
    if (b && !forcedBanner && !stale && Math.floor(now / 400) % 2 === 0) b = null;

    const o = buildPage(page, d, stale);

    ctx.clearRect(0, 0, 128, H);
    ctx.fillStyle = '#fff';

    if (H === 64) {
      // 标题（中文 12px，基线 12）+ 右上角状态
      drawLine(o.title, 0, 12);
      const st = (d.flags & F.QT_TRAVEL) ? '量子' : (d.flags & F.WEAPONS) ? '武器' : '';
      if (st) drawLineR(st, 128, 12);
      // 大字：5x7 放大 3 倍 → 21 行，占 14..34
      const bigEnd = drawText(o.big, 0, 14, 3);
      if (o.unit) drawLine(o.unit, bigEnd + 3, 35);
      // 两行信息，基线 49 / 62（中文 12px）
      drawLine(o.l1, 0, 49);
      // 底部反白横幅 50..63，只盖第二行
      if (b) drawBanner(b, 50, 14, 62);
      else drawLine(o.l2, 0, 62);
    } else {
      drawLine(o.title, 0, 11);
      drawText(o.big, 127 - textW(o.big, 2), 0, 2);
      drawLine(o.l1, 0, 30);
      if (b) drawBanner(b, 18, 14, 30);
    }

    // 1-bit 阈值：压掉抗锯齿灰边
    const img = ctx.getImageData(0, 0, 128, H);
    const px = img.data;
    for (let i = 0; i < px.length; i += 4) {
      if (px[i + 3] > 110) { px[i] = 0xc9; px[i + 1] = 0xf7; px[i + 2] = 0xff; px[i + 3] = 255; }
      else { px[i + 3] = 0; }
    }
    ctx.putImageData(img, 0, 0);
  }

  // ---------- 数据面板 ----------
  const $ = id => document.getElementById(id);
  function panel(d, stale, mode, age) {
    const pill = $('status'), st = $('statusTxt');
    pill.className = 'pill ' + (stale ? 'stale' : mode === 'mock' ? 'mock' : 'live');
    st.textContent = stale ? 'NO DATA' : mode === 'mock' ? 'MOCK 假数据' : 'LIVE 游戏数据';
    $('age').textContent = stale ? '' : (age + ' ms 前');
    if (stale) return;
    const g = (k, dv = 0) => (d[k] == null ? dv : d[k]);
    $('v_speed').textContent = p0(g('speed') * 3.6) + ' km/h';
    $('v_alt').textContent = (g('alt') < 0 ? '—' : p0(g('alt')) + ' m') + ' / ' + p0(g('radar_alt')) + ' m';
    $('v_hdg').textContent = p0(g('heading')) + '° / ' + p1(g('g')) + ' G';
    $('v_shield').textContent = p0(g('shield') * 100) + '% / ' + p0(g('hull') * 100) + '%';
    const qtNames = { 0: '—', 1: 'OFF', 2: 'IDLE', 3: 'ALIGN', 4: 'TRAV', 5: 'COOL' };
    $('v_qt').textContent = (qtNames[g('qt_state')] || g('qt_state')) + ' · ' + p0(g('qt_spool') * 100) + '%';
    $('v_sys').textContent = p0(g('hr')) + ' bpm · ' + p0(g('fps')) + ' · ' + p0(g('ping')) + ' ms';
    $('v_wpn').textContent = g('wpn_ready') + '/' + g('wpn_total');
  }

  // ---------- 轮询 ----------
  async function tick() {
    try {
      const r = await fetch('/api/state', { cache: 'no-store' });
      last = await r.json();
    } catch (e) {
      last = { d: {}, stale: true, mode: 'live' };
    }
    draw();
    panel(last.d || {}, last.stale, last.mode, last.age_ms);
  }

  // ---------- 控件 ----------
  $('b64').onclick = () => setSize(64);
  $('b32').onclick = () => setSize(32);
  function setSize(h) {
    H = h;
    cv.height = h;
    cv.className = h === 32 ? 'h32' : '';
    $('cap').textContent = `SSD1306 128×${h} · I2C · 约 4 倍放大`;
    $('b64').classList.toggle('on', h === 64);
    $('b32').classList.toggle('on', h === 32);
    draw();
  }
  $('bpause').onclick = e => {
    paused = !paused;
    e.target.classList.toggle('on', paused);
    e.target.textContent = paused ? '自动跟随' : '锁定本页';
  };
  $('bprev').onclick = () => { manualPage = (page + 3) % 4; manualUntil = performance.now() + 12000; page = manualPage; showPage(); draw(); };
  $('bnext').onclick = () => { manualPage = (page + 1) % 4; manualUntil = performance.now() + 12000; page = manualPage; showPage(); draw(); };
  function showPage() {
    const mode = manualPage !== null ? '手动（12 秒后回到自动）'
               : paused ? '已锁定' : '自动 · ' + (curWhy || '…');
    $('pageTxt').textContent = `第 ${page + 1}/4 页 · ${mode}`;
  }

  if (QS.get('h') === '32') setSize(32);

  setInterval(tick, 100);
  setInterval(showPage, 500);
  tick();
})();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def do_GET(self):                      # noqa: N802
        path = self.path.split("?")[0]
        if path == "/":
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/state":
            body = _payload().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)


def start(port, state, mode_getter):
    global STATE, MODE_GETTER
    STATE = state
    MODE_GETTER = mode_getter
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
