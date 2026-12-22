#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SC 遥测工作室（上位机）

一个本地网页应用：
  * 采集 Star Citizen 官方遥测（gRPC）或生成假数据，全部字段实时上屏
  * 自由搭建 OLED 页面：选字段、拼模板、配切页条件、定优先级
  * 右侧 128x64 实时预览，与真机同一套排版
  * 把当前页文本通过串口下发给 ESP32（固件的"远程页面"模式），改完立刻生效，不用重烧固件

用法（源码）：
  python studio.py --mock                 # 假数据，不插板子也能玩界面
  python studio.py --mock --serial COM3   # 假数据 + 推到板子
  python studio.py --serial COM3          # 游戏真数据（口令同 bridge.py）+ 推到板子

用法（打包后的 EXE）：双击即可。目录里有 passphrase.txt 就自动连游戏，没有就先用假数据。
浏览器打开 http://127.0.0.1:8124/
"""

import argparse
import json
import os
import re
import sys
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 打包成 exe 后：代码在临时解包目录，配置/口令要放在 exe 旁边
FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    BUNDLE = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    BUNDLE = APP_DIR

if FROZEN and (sys.stdout is None or sys.stderr is None):
    # 无控制台打包：把日志写进 exe 旁边的文件，崩溃时也能看
    _logf = open(os.path.join(APP_DIR, "上位机日志.txt"), "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _logf
    print("\n===== %s =====" % time.strftime("%Y-%m-%d %H:%M:%S"), flush=True)

HERE = APP_DIR
sys.path.insert(0, APP_DIR)
sys.path.insert(0, BUNDLE)
sys.path.insert(0, os.path.join(BUNDLE, "gen"))
sys.path.insert(0, os.path.join(APP_DIR, "gen"))

try:
    import bridge  # noqa: E402  复用它的 gRPC 采集/工具函数
except Exception as _e:      # noqa: BLE001  打包缺 grpc 时也能用假数据玩界面
    bridge = None
    print("[warn] 采集模块没加载成功（%s），只能用假数据" % _e, flush=True)

if bridge is None:
    class _BridgeShim:      # 位定义与 bridge.py 保持一致，保证 mock/条件判断照常工作
        FLAG_IN_VEHICLE = 1 << 0
        FLAG_LANDED = 1 << 1
        FLAG_GEAR_OUT = 1 << 2
        FLAG_VTOL_OUT = 1 << 3
        FLAG_SHIELDS = 1 << 4
        FLAG_QT_TRAVELING = 1 << 5
        FLAG_BOOST_CRIT = 1 << 6
        FLAG_BOOST_ON = 1 << 7
        FLAG_MODE_NAV = 1 << 8
        FLAG_MODE_SCM = 1 << 9
        FLAG_MODE_STEALTH = 1 << 10
        FLAG_WEAPONS = 1 << 11
        FLAG_QT_PRESENT = 1 << 12
        FLAG_LOW_HULL = 1 << 13
        FLAG_HIGH_G = 1 << 14
        FLAG_STALE = 1 << 15
    bridge = _BridgeShim()

CONFIG_PATH = os.path.join(APP_DIR, "ui_config.json")

# 文本帧里每段能塞多少 UTF-8 字节（对应固件 RemotePage 的缓冲：title[26] big[16] unit[10] l1[52] l2[52]，留 1 字节给结尾 0）
FIELD_BYTES = {"title": 25, "big": 15, "unit": 9, "l1": 51, "l2": 51}

# ------------------------------------------------------------------ 字段表
# 每个字段：key -> (中文名, 分组, 取值函数)
# 取值函数把原始 dict 变成"屏幕上那一小段字"，宽度自己控制（别超过 21 个半角）
def _f(v, nd=0):
    try:
        return ("%." + str(nd) + "f") % float(v)
    except (TypeError, ValueError):
        return "--"


def _dist(m):
    try:
        m = float(m)
    except (TypeError, ValueError):
        return "--"
    if m < 0:
        return "--"
    if m < 1000:
        return "%d m" % m
    if m < 1e6:
        return "%.1f km" % (m / 1e3)
    if m < 1e9:
        return "%.2f Mm" % (m / 1e6)
    return "%.2f Gm" % (m / 1e9)


QT_NAMES = {0: "无", 1: "关闭", 2: "待机", 3: "校准", 4: "跃迁", 5: "冷却"}


def _flags(d):
    return int(d.get("flags") or 0)


def _mode(d):
    f = _flags(d)
    if f & bridge.FLAG_MODE_NAV:
        return "NAV"
    if f & bridge.FLAG_MODE_SCM:
        return "SCM"
    if f & bridge.FLAG_MODE_STEALTH:
        return "STL"
    return "---"


def _gear(d):
    f = _flags(d)
    if f & bridge.FLAG_LANDED:
        return "落地"
    return "放下" if f & bridge.FLAG_GEAR_OUT else "收起"


def _land(d):
    return "落地" if _flags(d) & bridge.FLAG_LANDED else "飞行"


def _pct(v, nd=0):
    try:
        return ("%." + str(nd) + "f") % (float(v) * 100)
    except (TypeError, ValueError):
        return "--"


def _yn(b):
    return "是" if b else "否"


RAW = False        # True 时 _t 不截断（上位机字段列表要看全文，屏上仍然用截断版）


def _t(s, lim=21):
    """按屏宽截断：汉字算 2，超出加 .."""
    s = str(s or "")
    if not s:
        return "--"
    if RAW:
        return s
    tot, out = 0, []
    for ch in s:
        cw = 2 if ord(ch) > 0x2E7F else 1
        if tot + cw > lim:
            while out and tot + 2 > lim:
                tot -= 2 if ord(out[-1]) > 0x2E7F else 1
                out.pop()
            return "".join(out) + ".."
        out.append(ch)
        tot += cw
    return s


def _done(ms):
    try:
        ms = int(ms)
    except (TypeError, ValueError):
        return "--"
    if ms <= 0:
        return "无期限"
    left = ms / 1000.0 - time.time()
    if left <= 0:
        return "已结束"
    return "%d分%d秒" % (left // 60, left % 60)


def _hm(ms):
    try:
        ms = int(ms)
    except (TypeError, ValueError):
        return "--"
    if ms <= 0:
        return "--"
    return time.strftime("%H:%M", time.localtime(ms / 1000.0))


FIELDS = [
    # ---------------- 导航 / 飞行仪表
    ("speed",      "速度 km/h",  "导航", lambda d: _f((d.get("speed") or 0) * 3.6)),
    ("speed_ms",   "速度 m/s",   "导航", lambda d: _f(d.get("speed"))),
    ("alt",        "高度 m",     "导航", lambda d: "--" if (d.get("alt") or 0) < 0 else _f(d.get("alt"))),
    ("alt_km",     "高度 km",    "导航", lambda d: "--" if (d.get("alt") or 0) < 0 else _f((d.get("alt") or 0) / 1000, 1)),
    ("radar_alt",  "雷达高度 m", "导航", lambda d: _f(d.get("radar_alt"))),
    ("vspeed",     "垂直速度 m/s", "导航", lambda d: _f(d.get("vspeed"), 1)),
    ("heading",    "航向 °",     "导航", lambda d: _f(d.get("heading"))),
    ("g",          "G 值",       "导航", lambda d: _f(d.get("g"), 1)),
    ("g_max",      "G 上限",     "导航", lambda d: _f(d.get("g_max"), 1)),
    ("atmos",      "大气密度",   "导航", lambda d: _f(d.get("atmos"), 2)),
    ("h_fuel",     "氢燃料 %",   "导航", lambda d: _pct(d.get("h_fuel"))),
    ("q_fuel",     "量子燃料 %", "导航", lambda d: _pct(d.get("q_fuel"))),

    # ---------------- 舰船
    ("shield",     "护盾 %",     "舰船", lambda d: _pct(d.get("shield"))),
    ("hull",       "船体 %",     "舰船", lambda d: _pct(d.get("hull"))),
    ("shield_faces", "护盾面数", "舰船", lambda d: "%d 面" % int(d.get("shield_faces") or 0)),
    ("mode",       "飞行模式",   "舰船", lambda d: d.get("mode") or "--"),
    ("mode_spool", "模式就绪",   "舰船", lambda d: _yn(d.get("mode_spool"))),
    ("gear",       "起落架",     "舰船", lambda d: d.get("gear") or "--"),
    ("land",       "落地状态",   "舰船", lambda d: d.get("land") or "--"),
    ("vtol",       "垂直起降 VTOL",       "舰船", lambda d: d.get("vtol") or "--"),
    ("transform",  "变形机构",   "舰船", lambda d: d.get("transform") or "--"),
    ("lights",     "灯光",       "舰船", lambda d: _yn(d.get("lights"))),
    ("doors",      "舱门",       "舰船", lambda d: d.get("doors") or "--"),
    ("doors_lock", "舱门锁",     "舰船", lambda d: d.get("doors_lock") or "--"),
    ("boost",      "推进 %",     "舰船", lambda d: _pct(d.get("boost"))),
    ("boost_out",  "推进输出 %", "舰船", lambda d: _pct(d.get("boost_out"))),
    ("boost_on",   "推进开",     "舰船", lambda d: _yn(d.get("boost_on"))),
    ("boost_crit", "推进临界",   "舰船", lambda d: _yn(d.get("boost_crit"))),
    ("ship_name",  "舰船名称",   "舰船", lambda d: _t(d.get("ship_name"))),
    ("ship_maker", "制造商",     "舰船", lambda d: _t(d.get("ship_maker"), 16)),
    ("ship_class", "型号代码",   "舰船", lambda d: _t(d.get("ship_class"), 16)),
    ("ship_type",  "舰船类型",   "舰船", lambda d: d.get("ship_type") or "--"),

    # ---------------- 电源
    ("power_on",    "通电系统",   "电源", lambda d: "%d/9" % int(d.get("power_on") or 0)),
    ("power_plant", "动力装置",   "电源", lambda d: _yn(d.get("power_plant"))),
    ("engines",     "引擎",       "电源", lambda d: _yn(d.get("engines"))),
    ("pwr_weapons", "武器供电",   "电源", lambda d: _yn(d.get("pwr_weapons"))),
    ("coolers",     "冷却器",     "电源", lambda d: _yn(d.get("coolers"))),
    ("life_support", "生命维持",  "电源", lambda d: _yn(d.get("life_support"))),
    ("grav_gen",    "重力发生器", "电源", lambda d: _yn(d.get("grav_gen"))),
    ("sensors",     "传感器",     "电源", lambda d: _yn(d.get("sensors"))),
    ("shield_gen",  "护盾发生器", "电源", lambda d: _yn(d.get("shield_gen"))),
    ("shield_emit", "护盾发射器", "电源", lambda d: _yn(d.get("shield_emit"))),

    # ---------------- 告示牌
    ("ann_worst", "最严重告示", "告示牌", lambda d: d.get("ann_worst") or "--"),
    ("ann_pwr",   "电源灯",     "告示牌", lambda d: d.get("ann_pwr") or "--"),
    ("ann_wpn",   "武器灯",     "告示牌", lambda d: d.get("ann_wpn") or "--"),
    ("ann_thr",   "推进灯",     "告示牌", lambda d: d.get("ann_thr") or "--"),
    ("ann_shld",  "护盾灯",     "告示牌", lambda d: d.get("ann_shld") or "--"),
    ("ann_cool",  "冷却灯",     "告示牌", lambda d: d.get("ann_cool") or "--"),
    ("ann_qdrv",  "量子驱动灯", "告示牌", lambda d: d.get("ann_qdrv") or "--"),
    ("ann_radr",  "雷达灯",     "告示牌", lambda d: d.get("ann_radr") or "--"),
    ("ann_prox",  "近防灯",     "告示牌", lambda d: d.get("ann_prox") or "--"),
    ("ann_hit",   "受击灯",     "告示牌", lambda d: d.get("ann_hit") or "--"),
    ("ann_misl",  "导弹灯",     "告示牌", lambda d: d.get("ann_misl") or "--"),

    # ---------------- 飞行辅助
    ("ifcs_coupled",    "耦合模式",     "飞行辅助", lambda d: d.get("ifcs_coupled") or "--"),
    ("ifcs_esp",        "摇杆精度 ESP",          "飞行辅助", lambda d: d.get("ifcs_esp") or "--"),
    ("ifcs_gcomp",      "重力补偿",     "飞行辅助", lambda d: d.get("ifcs_gcomp") or "--"),
    ("ifcs_gsafe",      "G 安全",       "飞行辅助", lambda d: d.get("ifcs_gsafe") or "--"),
    ("ifcs_cruise",     "巡航模式",     "飞行辅助", lambda d: d.get("ifcs_cruise") or "--"),
    ("ifcs_limit",      "速度限制",     "飞行辅助", lambda d: d.get("ifcs_limit") or "--"),
    ("ifcs_prox",       "近防辅助",     "飞行辅助", lambda d: d.get("ifcs_prox") or "--"),
    ("ifcs_prox_land",  "着陆辅助",     "飞行辅助", lambda d: d.get("ifcs_prox_land") or "--"),
    ("ifcs_stab",       "稳定性",       "飞行辅助", lambda d: d.get("ifcs_stab") or "--"),
    ("ifcs_core",       "驾驶核心 IFCS",    "飞行辅助", lambda d: d.get("ifcs_core") or "--"),
    ("ifcs_command",    "舵面控制",     "飞行辅助", lambda d: d.get("ifcs_command") or "--"),
    ("ifcs_wind",       "风补偿",       "飞行辅助", lambda d: d.get("ifcs_wind") or "--"),
    ("gsafe_boost",     "推进破 G 安全", "飞行辅助", lambda d: _yn(d.get("gsafe_boost"))),
    ("hud_scm",         "SCM 模式 HUD", "飞行辅助", lambda d: _yn(d.get("hud_scm"))),
    ("hud_nav",         "NAV 模式 HUD", "飞行辅助", lambda d: _yn(d.get("hud_nav"))),
    ("hud_labels",      "HUD 标签开关",     "飞行辅助", lambda d: _yn(d.get("hud_labels"))),
    ("course_pred",     "航迹预测",     "飞行辅助", lambda d: _yn(d.get("course_pred"))),
    ("light_amp",       "灯光增强",     "飞行辅助", lambda d: _yn(d.get("light_amp"))),
    ("turret_amp",      "炮塔灯光增强", "飞行辅助", lambda d: _yn(d.get("turret_amp"))),

    # ---------------- 量子
    ("qt",       "量子状态",   "量子", lambda d: QT_NAMES.get(int(d.get("qt_state") or 0), "?")),
    ("qt_spool", "量子充能 %", "量子", lambda d: _pct(d.get("qt_spool"))),
    ("qt_calib", "量子校准 %", "量子", lambda d: _pct(d.get("qt_calib"))),
    ("qt_eta",   "量子到达 ETA s", "量子", lambda d: _f(d.get("qt_eta"))),
    ("qt_dist",  "剩余距离",   "量子", lambda d: _dist(d.get("qt_dist"))),
    ("qt_dest",  "量子目标",   "量子", lambda d: _t(d.get("qt_dest"))),

    # ---------------- 武器
    ("wpn",          "武器就绪",  "武器", lambda d: "%d/%d" % (int(d.get("wpn_ready") or 0), int(d.get("wpn_total") or 0))),
    ("wpn_power",    "通电武器",  "武器", lambda d: "%d 个" % int(d.get("wpn_power") or 0)),
    ("wpn_name",     "主武器",    "武器", lambda d: _t(d.get("wpn_name"))),
    ("wpn_preset",   "武器预设",  "武器", lambda d: _t(d.get("wpn_preset"))),
    ("wpn_preset_no", "预设编号", "武器", lambda d: "%d" % int(d.get("wpn_preset_no") or 0)),
    ("cm_decoy",     "干扰弹",    "武器", lambda d: "%d 发" % int(d.get("cm_decoy") or 0)),
    ("cm_noise",     "噪声弹",    "武器", lambda d: "%d 发" % int(d.get("cm_noise") or 0)),
    ("gimbal",       "云台锁定",  "武器", lambda d: _yn(d.get("gimbal"))),
    ("lag_pip",      "延迟准星",  "武器", lambda d: _yn(d.get("lag_pip"))),
    ("wpn_stagger",  "交替射击",  "武器", lambda d: _yn(d.get("wpn_stagger"))),
    ("wpn_prec",     "瞄准线",    "武器", lambda d: _yn(d.get("wpn_prec"))),
    ("wpn_single_pip", "单点准星", "武器", lambda d: _yn(d.get("wpn_single_pip"))),
    ("wpn_pip_fade", "准星淡出",  "武器", lambda d: _yn(d.get("wpn_pip_fade"))),
    ("wpn_magnified", "武器 UI 放大", "武器", lambda d: _yn(d.get("wpn_magnified"))),
    ("gunfire",      "开火反馈",  "武器", lambda d: _f(d.get("gunfire"), 2)),
    ("shaker",       "震动反馈",  "武器", lambda d: _f(d.get("shaker"), 2)),

    # ---------------- 生命 / 环境
    ("hp",        "血量 %",   "生命", lambda d: _pct(d.get("hp"))),
    ("oxygen",    "氧气 %",   "生命", lambda d: _pct(d.get("oxygen"))),
    ("hunger",    "饥饿 %",   "生命", lambda d: _pct(d.get("hunger"))),
    ("thirst",    "口渴 %",   "生命", lambda d: _pct(d.get("thirst"))),
    ("body_temp", "体温 ℃",   "生命", lambda d: _f(d.get("body_temp"), 1)),
    ("hr",        "心率",     "生命", lambda d: _f(d.get("hr"))),
    ("pressure",  "舱压 kPa", "生命", lambda d: _f(d.get("pressure"), 1)),
    ("gravity",   "个人重力 G", "生命", lambda d: _f(d.get("gravity"), 2)),
    ("intox",     "醉酒值",   "生命", lambda d: "%d" % int(d.get("intox") or 0)),
    ("ext_temp",  "外界温度 ℃", "生命", lambda d: _f(d.get("ext_temp"), 1)),
    ("radiation", "辐射",     "生命", lambda d: _f(d.get("radiation"), 3)),
    ("breathable", "可呼吸",  "生命", lambda d: _yn(d.get("breathable"))),

    # ---------------- 角色 / 任务
    ("player",       "玩家名",    "角色", lambda d: _t(d.get("player"), 16)),
    ("locomotion",   "行动状态",  "角色", lambda d: d.get("locomotion") or "--"),
    ("crew",         "乘员角色",  "角色", lambda d: d.get("crew") or "--"),
    ("seat",         "座位",      "角色", lambda d: _t(d.get("seat"), 16)),
    ("operator",     "操作模式",  "角色", lambda d: d.get("operator") or "--"),
    ("uec",          "信用点 UEC",  "角色", lambda d: "%d" % int(d.get("uec") or 0)),
    ("loc",          "所在位置",  "角色", lambda d: _t(d.get("loc"))),
    ("loc_sys",      "所在星系",  "角色", lambda d: _t(d.get("loc_sys"), 16)),
    ("loc_deep",     "所在地点",  "角色", lambda d: _t(d.get("loc_deep"))),
    ("jurisdiction", "管辖",      "角色", lambda d: _t(d.get("jurisdiction"), 16)),
    ("armistice",    "停火区",    "角色", lambda d: _yn(d.get("armistice"))),
    ("crime",        "犯罪值",    "角色", lambda d: "%d" % int(d.get("crime") or 0)),
    ("contract",       "追踪任务",   "角色", lambda d: _t(d.get("contract"))),
    ("contract_obj",   "当前目标",   "角色", lambda d: _t(d.get("contract_obj"))),
    ("contract_prog",  "目标进度",   "角色", lambda d: "%d/%d" % (int(d.get("contract_done") or 0), int(d.get("contract_total") or 0))),
    ("contract_giver", "发布者",     "角色", lambda d: _t(d.get("contract_giver"), 16)),
    ("contract_left",  "任务剩余",   "角色", lambda d: _done(d.get("contract_left"))),

    # ---------------- 游戏 / 性能
    ("game_state",   "游戏状态",   "游戏", lambda d: d.get("game_state") or "--"),
    ("menu_open",    "菜单打开",   "游戏", lambda d: _yn(d.get("menu_open"))),
    ("game_mode",    "游戏模式",   "游戏", lambda d: _t(d.get("game_mode"), 16)),
    ("shard",        "服务器名",   "游戏", lambda d: _t(d.get("shard"))),
    ("shard_id",     "服务器 ID",  "游戏", lambda d: _t(d.get("shard_id"), 16)),
    ("universe_time", "宇宙时间",  "游戏", lambda d: _hm(d.get("universe_time"))),
    ("fps",          "帧率",       "游戏", lambda d: _f(d.get("fps"))),
    ("frame_ms",     "帧时间 ms",  "游戏", lambda d: _f(d.get("frame_ms"), 1)),
    ("main_ms",      "主线程 ms",  "游戏", lambda d: _f(d.get("main_ms"), 1)),
    ("render_ms",    "渲染 ms",    "游戏", lambda d: _f(d.get("render_ms"), 1)),
    ("gpu_ms",       "显卡耗时 ms",     "游戏", lambda d: _f(d.get("gpu_ms"), 1)),
    ("server_fps",   "服务器帧率", "游戏", lambda d: _f(d.get("server_fps"), 1)),
    ("hitch",        "卡顿次数",   "游戏", lambda d: "%d" % int(d.get("hitch") or 0)),
    ("vram",         "显存 MB",    "游戏", lambda d: "%d/%d" % (int(d.get("vram_used") or 0), int(d.get("vram_budget") or 0))),
    ("ping",         "延迟 ms",    "游戏", lambda d: _f(d.get("ping"))),
    ("loss",         "丢包 %",     "游戏", lambda d: _f(d.get("loss"), 2)),
    ("net_in",       "网络下行 Mbps",  "游戏", lambda d: _f((d.get("net_in") or 0) / 1e6, 2)),
    ("net_out",      "网络上行 Mbps",  "游戏", lambda d: _f((d.get("net_out") or 0) / 1e6, 2)),

    # ---------------- 调试
    ("fid",       "帧号",     "调试", lambda d: "%d" % int(d.get("seq") or 0)),
    ("game_time", "游戏时间", "调试", lambda d: _hm(d.get("game_time"))),
    ("flags",     "标志位",   "调试", lambda d: "0x%04X" % int(d.get("flags") or 0)),
]
FIELD_MAP = {k: (label, grp, fn) for k, label, grp, fn in FIELDS}


# 切页条件：key -> (中文说明, 需要阈值?, 判断函数)
def _n(d, k, dv=0.0):
    """取一个能参与比较的数字：'--'、None、'12 ms' 都能安全处理"""
    v = d.get(k) if d else None
    try:
        return float(v)
    except (TypeError, ValueError):
        m = re.match(r"-?\d+(?:\.\d+)?", str(v or "").strip().replace(",", ""))
        return float(m.group(0)) if m else dv


CONDS = [
    ("",             "默认（兜底页）", False, lambda d, thr: True),

    # ---- 人在哪 / 在干什么 ----
    ("in_ship",      "已登船（有舰船数据）", False, lambda d, thr: bool(_flags(d) & bridge.FLAG_IN_VEHICLE)),
    ("on_foot",      "步行中（没上船）",     False, lambda d, thr: not (_flags(d) & bridge.FLAG_IN_VEHICLE)),
    ("loco_walk",    "人物在走（步行）",     False, lambda d, thr: d.get("locomotion") == "步行"),
    ("loco_eva",     "人物在 EVA",           False, lambda d, thr: d.get("locomotion") == "EVA"),
    ("loco_seat",    "人物坐着",             False, lambda d, thr: d.get("locomotion") == "坐姿"),
    ("crew_pilot",   "我是驾驶员",           False, lambda d, thr: d.get("crew") == "驾驶员"),
    ("crew_gunner",  "我是炮手",             False, lambda d, thr: d.get("crew") == "炮手"),
    ("crew_pass",    "我是乘员",             False, lambda d, thr: d.get("crew") == "乘员"),

    # ---- 飞行模式 / 姿态 ----
    ("mode_scm",     "模式 SCM",             False, lambda d, thr: bool(_flags(d) & bridge.FLAG_MODE_SCM)),
    ("mode_nav",     "模式 NAV",             False, lambda d, thr: bool(_flags(d) & bridge.FLAG_MODE_NAV)),
    ("mode_stealth", "模式 隐身",            False, lambda d, thr: bool(_flags(d) & bridge.FLAG_MODE_STEALTH)),
    ("speed_gt",     "速度高于",             True,  lambda d, thr: _n(d, "speed") > thr),
    ("speed_lt",     "速度低于",             True,  lambda d, thr: _n(d, "speed") < thr),
    ("stopped",      "基本静止",             True,  lambda d, thr: _n(d, "speed") < max(0.1, thr)),
    ("alt_lt",       "高度低于",             True,  lambda d, thr: _n(d, "alt") < thr),
    ("diving",       "下坠快于",             True,  lambda d, thr: _n(d, "vspeed") < -abs(thr)),
    ("climbing",     "爬升快于",             True,  lambda d, thr: _n(d, "vspeed") > abs(thr)),
    ("gear_down",    "起落架放下",           False, lambda d, thr: bool(_flags(d) & bridge.FLAG_GEAR_OUT)),
    ("gear_up",      "起落架收起",           False, lambda d, thr: bool(_flags(d) & bridge.FLAG_IN_VEHICLE) and not (_flags(d) & bridge.FLAG_GEAR_OUT)),
    ("landed",       "已着陆",               False, lambda d, thr: bool(_flags(d) & bridge.FLAG_LANDED)),
    ("airborne",     "在空中（未着陆）",     False, lambda d, thr: bool(_flags(d) & bridge.FLAG_IN_VEHICLE) and not (_flags(d) & bridge.FLAG_LANDED)),
    ("gear_or_land", "起落架放下/着陆",      False, lambda d, thr: bool(_flags(d) & (bridge.FLAG_GEAR_OUT | bridge.FLAG_LANDED))),
    ("door_open",    "舱门打开",             False, lambda d, thr: d.get("doors") == "开"),

    # ---- 战斗 / 身体 / 油量 ----
    ("wpn_out",      "武器已就绪",           False, lambda d, thr: _n(d, "wpn_ready") > 0),
    ("gunfire",      "正在开火",             False, lambda d, thr: _n(d, "gunfire") > 0),
    ("boost_low",    "推进见底",             True,  lambda d, thr: (d.get("boost") or 1) * 100 < thr),
    ("hr_gt",        "心率高于",             True,  lambda d, thr: _n(d, "hr") > thr),
    ("g_gt",         "G 值高于",             True,  lambda d, thr: abs(_n(d, "g")) > abs(thr)),
    ("hfuel_lt",     "氢燃料低于",           True,  lambda d, thr: _n(d, "h_fuel") * 100 < thr),
    ("qfuel_lt",     "量子燃料低于",         True,  lambda d, thr: _n(d, "q_fuel") * 100 < thr),
    ("oxygen_lt",    "氧气低于",             True,  lambda d, thr: _n(d, "oxygen") * 100 < thr),
    ("hull_lt",      "船体低于",             True,  lambda d, thr: (d.get("hull") or 1) * 100 < thr),
    ("shield_lt",    "护盾低于",             True,  lambda d, thr: (d.get("shield") or 1) * 100 < thr),

    # ---- 量子 ----
    ("qt_standby",   "量子待机",             False, lambda d, thr: int(d.get("qt_state") or 0) == 2),
    ("qt_align",     "量子校准中",           False, lambda d, thr: int(d.get("qt_state") or 0) == 3),
    ("qt_travel",    "量子跃迁中",           False, lambda d, thr: int(d.get("qt_state") or 0) == 4),
    ("qt_any",       "量子校准/跃迁",        False, lambda d, thr: int(d.get("qt_state") or 0) in (3, 4)),
    ("qt_has_dest",  "有量子目标",           False, lambda d, thr: bool(d.get("qt_dest"))),

    # ---- 环境 / 系统 ----
    ("armistice",    "在禁火区",             False, lambda d, thr: bool(d.get("armistice"))),
    ("low_hull_flag","船体告警灯亮",         False, lambda d, thr: bool(_flags(d) & bridge.FLAG_LOW_HULL)),
    ("high_g_flag",  "G 告警灯亮",           False, lambda d, thr: bool(_flags(d) & bridge.FLAG_HIGH_G)),
    ("lag",          "延迟高或帧率低",       True,  lambda d, thr: (d.get("ping") or 0) > thr or (d.get("fps") or 999) < max(10, 60 - thr / 6)),
    ("ping_gt",      "延迟高于",             True,  lambda d, thr: (d.get("ping") or 0) > thr),
    ("fps_lt",       "帧率低于",             True,  lambda d, thr: (d.get("fps") or 999) < thr),
]
COND_MAP = {k: (label, need_thr, fn) for k, label, need_thr, fn in CONDS}

DEFAULT_CONFIG = {
    "hz": 10,
    "dwell_ms": 1800,
    "pages": [
        {"name": "护盾", "title": "护盾", "big": "{shield}", "unit": "%",
         "l1": "船体{hull}% 推{boost}%", "l2": "{mode} {gear} 心率{hr}",
         "cond": "hull_lt", "thr": 25},
        {"name": "量子", "title": "量子", "big": "{qt_spool}", "unit": "%",
         "l1": "校准{qt_calib}% 武器{wpn}", "l2": "ETA {qt_eta}s {qt_dist}",
         "cond": "qt_any", "thr": 0},
        {"name": "系统", "title": "系统", "big": "{fps}", "unit": "帧",
         "l1": "帧率{fps} 延迟{ping}ms", "l2": "心率{hr} 武器{wpn}",
         "cond": "lag", "thr": 120},
        {"name": "飞行", "title": "飞行", "big": "{speed}", "unit": "km/h",
         "l1": "高{alt_km}km 雷{radar_alt}", "l2": "航{heading} G{g} 推{boost}",
         "cond": "", "thr": 0},
    ],
}


# ------------------------------------------------------------------ 状态
class Store:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.at = 0.0
        self.count = 0

    def put(self, d):
        with self.lock:
            self.data, self.at = d, time.monotonic()
            self.count += 1

    def get(self):
        with self.lock:
            return self.data, self.at


STATE = Store()
MODE = "mock"
PG = {"idx": 0, "since": 0.0, "want": 0, "want_since": 0.0, "why": "启动"}
CFG = json.loads(json.dumps(DEFAULT_CONFIG))
CFG_LOCK = threading.Lock()
SER = {"port": None, "on": False, "ser": None, "sent": 0, "err": "",
       "frame": None, "frame_at": 0.0, "bad": 0,
       "rxbuf": "", "bmp_ok": 0, "bmp_bad": 0, "bmp_live": 0}


def load_cfg():
    global CFG
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                c = json.load(f)
            if isinstance(c.get("pages"), list) and c["pages"]:
                CFG = c
                return True
        except Exception as e:      # noqa: BLE001
            print("[cfg] 读取失败，用默认配置:", e, flush=True)
    return False


def save_cfg():
    with CFG_LOCK:
        c = json.loads(json.dumps(CFG))
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=2)


# ------------------------------------------------------------------ 渲染
TPL = re.compile(r"\{([a-z_]+)\}")


def values(d, full=False):
    """full=True 返回不截断的完整值（只给上位机界面用；下发到屏仍走截断版）"""
    global RAW
    if not d:
        return {k: "--" for k, label, grp, fn in FIELDS}
    old = RAW
    RAW = bool(full)
    try:
        return {k: fn(d) for k, label, grp, fn in FIELDS}
    finally:
        RAW = old


def render_page(page, d, stale):
    vals = values(d)

    def sub(m):
        k = m.group(1)
        v = vals.get(k)
        if v is None:
            return "[%s?]" % k          # 模板里写错字段名时，屏上直接暴露出来
        return "" if v is None else str(v)

    txt = {f: TPL.sub(sub, page.get(f) or "") for f in ("title", "big", "unit", "l1", "l2")}
    if stale:
        txt["title"] = "无数据" if not page.get("title") else page.get("title")
    return txt


# ------------------------------------------------------------------ 自由版式
# 一页 = 若干元素，每项自己带坐标 / 尺寸；PC 渲染成 128×64 点阵下发，真机只负责贴图。
EL_TYPES = [("text", "文本"), ("big", "大字"), ("bar", "进度条"),
            ("line", "横线"), ("box", "方框")]
EL_SIZES = [11, 12, 16, 24]
EL_TYPE_MAP = dict(EL_TYPES)


def page_els(page):
    els = page.get("els") if isinstance(page, dict) else None
    return els if isinstance(els, list) else []


# 中文在 1bpp 屏上小于 16 像素会糊成一团（宋体 12 号阈值化之后基本认不出字），
# 所以带中文的文字元素最小按 16 号画；纯英文数字仍然可以用 11/12 号。
def has_cjk(s):
    for ch in str(s or ""):
        if "\u3400" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" or "\u3000" <= ch <= "\u303f":
            return True
    return False


def eff_size(e):
    """元素实际用的字号：带中文的太小的自动提到 16"""
    t = e.get("t") or "text"
    if t not in ("text", "big"):
        return int(e.get("size") or 12)
    size = int(e.get("size") or 12)
    if size < 16 and has_cjk(e.get("s")):
        return 16
    return size


def is_free(page):
    """这一页是自由版式（有 els 就用点阵下发，没有就走固件内置排版）"""
    return bool(page_els(page))


def new_el(t="text", x=0, y=16, size=16, s=""):
    el = {"t": t, "x": x, "y": y, "size": size, "s": s}
    if t == "bar":
        el.update(w=60, h=8, v="{shield}", max=100, label="")
    elif t == "line":
        el.update(w=128)
    elif t == "box":
        el.update(w=60, h=12)
    return el


def els_from_std(page):
    """把标准版式的五段文字转成自由版式元素（转换后再随便挪）

    64 行屏幕装不下“16 号标题 + 24 号大字 + 两行 16 号说明”，所以按内容自适应：
      有第二行说明 -> 四行都不超过 16 号（4×16 = 64，正好铺满）
      没有第二行   -> 大字用 24 号，第一行说明落在最底下
    """
    l1, l2 = page.get("l1") or "", page.get("l2") or ""
    out = [new_el("text", 0, 16, 16, page.get("title") or "")]
    if l2:
        out.append(new_el("big", 0, 33, 16, page.get("big") or ""))
        out.append(new_el("text", 58, 32, 12, page.get("unit") or ""))
        out.append(new_el("text", 0, 49, 16, l1))
        out.append(new_el("text", 0, 63, 16, l2))
    else:
        out.append(new_el("big", 0, 43, 24, page.get("big") or ""))
        out.append(new_el("text", 58, 41, 12, page.get("unit") or ""))
        out.append(new_el("text", 0, 62, 16, l1))
    return out


def _num(s):
    """从渲染结果里抠出数字：'62' / '62%' / '-3.4 m' / '12 s' 都能用"""
    m = re.match(r"-?\d+(?:\.\d+)?", str(s or "").strip().replace(",", ""))
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def render_els(page, d, stale):
    """把元素模板替换成当前值（不画像素，只出文本/数值）"""
    vals = values(d)
    if stale and not page_els(page):
        return []

    def sub(s):
        return TPL.sub(lambda m: str(vals.get(m.group(1), "[%s?]" % m.group(1))), str(s or ""))

    out = []
    for e in page_els(page):
        it = dict(e)
        it["s"] = sub(e.get("s"))
        it["label"] = sub(e.get("label")) if e.get("label") else ""
        it["val"] = _num(sub(e.get("v"))) if e.get("v") else None
        out.append(it)
    return out


# ------------------------------------------------------------------ 两种下行帧
BMP_MAGIC = b"\xA5\x5A"


def frame_text(txt):
    """文本帧：固件按自己的排版画（P|标题|大字|单位|行1|行2）"""
    line = "P|" + "|".join(_clean(txt[k], FIELD_BYTES[k])
                           for k in ("title", "big", "unit", "l1", "l2")) + "\n"
    return line.encode("utf-8")


def frame_bmp(buf):
    """点阵帧：0xA5 0x5A + 1024 字节（SSD1306 原生显存：8 页 × 128 列，bit0 在页顶，1=亮）+ CRC16"""
    buf = bytes(buf)
    if len(buf) != 1024:
        raise ValueError("点阵必须是 128x64 = 1024 字节")
    return BMP_MAGIC + buf + struct.pack("<H", _crc16(buf))


def _crc16(data):
    if bridge is not None:
        return bridge.crc16_ccitt(data)
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def pick_page(d, stale):
    pages = CFG.get("pages") or DEFAULT_CONFIG["pages"]
    if stale:
        for i, p in enumerate(pages):
            if p.get("cond") == "":
                return i, "无数据"
        return 0, "无数据"
    for i, p in enumerate(pages):
        cond = p.get("cond") or ""
        if not cond:
            continue
        ent = COND_MAP.get(cond)
        if ent and ent[2](d or {}, float(p.get("thr") or 0)):
            return i, ent[0]
    for i, p in enumerate(pages):
        if not (p.get("cond") or ""):
            return i, "默认"
    return 0, "默认"


def tick_page(d, stale):
    """带防抖的切页：新页要连续想切 300ms，且当前页至少显示 dwell_ms"""
    now = time.monotonic()
    want, why = pick_page(d, stale)
    if not PG.get("init"):                  # 第一帧直接定页，不要停在 0 号页
        PG.update(idx=want, since=now, want=want, want_since=now, why=why, init=True)
        return want
    if want != PG["want"]:
        PG["want"], PG["want_since"] = want, now
    if want != PG["idx"]:
        if (now - PG["want_since"]) >= 0.3 and (now - PG["since"]) * 1000 >= CFG.get("dwell_ms", 1800):
            PG["idx"], PG["since"], PG["why"] = want, now, why
    else:
        PG["why"] = why
    return PG["idx"]


# ------------------------------------------------------------------ 假数据
def mock_worker():
    """演一轮完整的战斗剧本来演示切页：巡航 → 量子 → 挨打 → 掉帧 → 落地"""
    t0 = time.monotonic()
    seq = 0
    while True:
        t = time.monotonic() - t0
        cyc = t % 60.0                       # 60 秒一轮
        d = bridge._blank()
        d.update(seq=seq, wpn_ready=3, wpn_total=4, game_time=int(time.time() * 1000),
                 # 舰船身份
                 ship_name="Aegis Sabre", ship_maker="Aegis Dynamics", ship_class="AEGS_Sabre",
                 ship_type="飞船", shield_faces=6, lights=True, doors="关", doors_lock="未锁",
                 mode="SCM", mode_spool=True, vtol="收起", transform="收起",
                 g_max=9.4, atmos=0.94, h_fuel=0.66, q_fuel=0.48,
                 boost_out=0.6, boost_on=True, boost_crit=False,
                 # 电源
                 power_on=9, power_plant=True, engines=True, pwr_weapons=True, coolers=True,
                 life_support=True, grav_gen=True, sensors=True, shield_gen=True, shield_emit=True,
                 # 告示牌
                 ann_pwr="正常", ann_wpn="正常", ann_thr="正常", ann_shld="正常",
                 ann_cool="正常", ann_qdrv="正常", ann_radr="正常", ann_prox="正常",
                 ann_hit="正常", ann_misl="正常", ann_worst="正常",
                 # 飞行辅助
                 ifcs_coupled="开", ifcs_esp="开", ifcs_gcomp="开", ifcs_gsafe="关",
                 ifcs_cruise="无", ifcs_limit="关", ifcs_prox="无", ifcs_prox_land="无",
                 ifcs_stab="开", ifcs_core="无", ifcs_wind="开", gsafe_boost=False,
                 hud_scm=False, hud_nav=True, hud_labels=True, course_pred=False,
                 light_amp=False, turret_amp=False,
                 # 武器
                 wpn_power=4, wpn_name="Tarantula GT-870", wpn_preset="Laser Repeat",
                 wpn_preset_no=1, cm_decoy=48, cm_noise=12, gimbal=True, lag_pip=False,
         wpn_stagger=True, wpn_prec=True, wpn_single_pip=False, wpn_pip_fade=True,
         wpn_magnified=False,
                 # 生命 / 环境
                 hp=0.86, oxygen=0.95, hunger=0.62, thirst=0.58, body_temp=36.6,
                 pressure=101.3, gravity=1.0, intox=0,
                 ext_temp=-42.5, radiation=0.02, breathable=True,
                 # 角色 / 任务
                 player="Nomad", locomotion="坐姿", crew="驾驶员", seat="Pilot",
                 uec=248150, operator="飞行",
                 loc="斯坦顿 / 十字军 / 耶拉", loc_sys="斯坦顿", loc_deep="耶拉",
                 jurisdiction="UEE 领地", armistice=False, crime=0,
                 contract="货物运输：耶拉", contract_obj="把 6 SCU 货送到轨道站",
                 contract_done=1, contract_total=3, contract_giver="红风物流",
                 contract_left=int(time.time() * 1000) + 900_000,
                 # 游戏 / 性能
                 game_state="游戏中", menu_open=False, game_mode="PU",
                 shard="Perseus (US East)", shard_id="pub_use1_1234567",
                 universe_time=int(time.time() * 1000), server_fps=29.5, hitch=2,
                 frame_ms=16.7, main_ms=9.1, render_ms=12.3, gpu_ms=14.6,
                 vram_used=8324, vram_budget=12288, loss=0.1,
                 net_in=125000, net_out=42000)

        d["flags"] = bridge.FLAG_IN_VEHICLE | bridge.FLAG_SHIELDS | bridge.FLAG_WEAPONS | bridge.FLAG_QT_PRESENT
        d["flags"] |= bridge.FLAG_MODE_SCM

        if cyc < 14:                          # 巡航
            k = cyc / 14
            d.update(speed=130 + 90 * k, alt=14200 + 1200 * k, radar_alt=300 + 90 * k,
                     heading=(275 + 22 * k) % 360, shield=0.98, hull=0.96,
                     boost=0.62, g=1.0 + 2 * abs(k - 0.5), hr=74 + 6 * k, fps=60, ping=38)
        elif cyc < 24:                        # 量子校准 → 跃迁
            k = (cyc - 14) / 10
            d["qt_state"] = 3 if k < 0.5 else 4
            d["qt_calib"] = min(1.0, k * 2) if k < 0.5 else 1.0
            d["qt_spool"] = min(1.0, 0.1 + k)
            d["qt_eta"] = max(0, 22 - 22 * k)
            d["qt_dist"] = max(0, 2.4e6 * (1 - k))
            d.update(speed=880, alt=18000, radar_alt=420, shield=0.9, hull=0.88,
                     hr=88, fps=58, ping=42, g=1.2, boost=0.5)
            if k >= 0.5:
                d["flags"] |= bridge.FLAG_QT_TRAVELING
        elif cyc < 36:                        # 挨打：护盾掉光、船体告急
            k = (cyc - 24) / 12
            d.update(speed=420 - 240 * k, alt=9000 - 5000 * k, radar_alt=180, heading=300,
                     shield=max(0.0, 0.85 - 1.4 * k), hull=max(0.18, 0.86 - 0.95 * k),
                     hr=96 + 30 * k, fps=54, ping=48, g=4 + 5 * k, boost=max(0.05, 0.5 - 0.45 * k),
                     gunfire=0.7, shaker=0.4)
            if d["hull"] < 0.25:
                d["flags"] |= bridge.FLAG_LOW_HULL
            if d["g"] >= 7:
                d["flags"] |= bridge.FLAG_HIGH_G
            if d["boost"] < 0.1:
                d["flags"] |= bridge.FLAG_BOOST_CRIT
        elif cyc < 46:                        # 掉帧 + 延迟飙高（服务器卡）
            k = (cyc - 36) / 10
            d.update(speed=260, alt=5000, radar_alt=120, heading=15,
                     shield=0.5, hull=0.55, hr=92, boost=0.4, g=2.0,
                     fps=52 - 26 * min(1, k * 1.4), ping=45 + 160 * min(1, k * 1.3))
        else:                                 # 进场着陆
            k = (cyc - 46) / 14
            d.update(speed=max(0, 220 - 220 * k), alt=max(0, 1200 - 1200 * k), radar_alt=max(0, 60 - 60 * k),
                     heading=90, shield=1.0, hull=0.7, hr=78, boost=0.8, g=1.0, fps=60, ping=40)
            if k > 0.55:
                d["flags"] |= bridge.FLAG_GEAR_OUT | bridge.FLAG_LANDED
                if k > 0.85:
                    d["flags"] &= ~bridge.FLAG_IN_VEHICLE

        # 派生量：跟着剧本走，让"告示牌 / 起落架 / 操作模式"这些也有戏
        d["gear"] = "展开" if cyc > 48 else "收起"
        d["land"] = "落地" if cyc > 52 else "飞行"
        d["vtol"] = "展开" if cyc > 50 else "收起"
        d["transform"] = d["gear"]
        d["vspeed"] = (-40.0 * (1 - abs(((cyc - 46) / 14) - 0.6)) if cyc > 46 else 0.0)
        hit = d["shield"] < 0.4
        d["ann_hit"] = "主闪" if hit else "正常"
        d["ann_shld"] = "次亮" if hit else "正常"
        d["ann_worst"] = "主闪" if hit else "正常"
        d["qt_dest"] = "耶拉 · 采矿站 12" if d["qt_state"] in (3, 4) else "未指定"
        d["operator"] = ("量子导航" if d["qt_state"] in (3, 4)
                         else ("战斗" if 24 <= cyc < 36 else "飞行"))
        d["hp"] = min(1.0, 0.55 + d["hull"] * 0.4)

        seq += 1
        STATE.put(d)
        time.sleep(0.05)


# ------------------------------------------------------------------ 串口
def serial_open(port):
    import serial
    s = serial.Serial()
    s.port = port
    s.baudrate = 921600
    s.timeout = 0
    try:
        s.dtr = False
        s.rts = False
    except Exception:      # noqa: BLE001
        pass
    s.open()
    try:
        s.dtr = False
        s.rts = False
    except Exception:      # noqa: BLE001
        pass
    return s


def _clean(s, maxbytes=None):
    """串口协议里 '|' 和换行是分隔符，替换掉；再按固件缓冲区做 UTF-8 字节级截断"""
    s = str(s or "").replace("|", "/").replace("\r", " ").replace("\n", " ")
    if maxbytes:
        while len(s.encode("utf-8")) > maxbytes and s:
            s = s[:-1]
    return s


def serial_worker():
    while True:
        if not SER["on"] or not SER["port"]:
            time.sleep(0.2)
            continue
        if SER["ser"] is None:
            try:
                SER["ser"] = serial_open(SER["port"])
                SER["err"] = ""
                print("[serial] %s @ 921600" % SER["port"], flush=True)
            except Exception as e:      # noqa: BLE001
                SER["err"] = "打不开 %s: %s" % (SER["port"], e)
                SER["on"] = False
                print("[serial]", SER["err"], flush=True)
                time.sleep(1.0)
                continue
        d, at = STATE.get()
        stale = d is None or (time.monotonic() - at) > 2.0
        with CFG_LOCK:
            pages = json.loads(json.dumps(CFG.get("pages") or DEFAULT_CONFIG["pages"]))
            hz = float(CFG.get("hz") or 10)

        # GUI 已经把"该发什么"渲染好了（文本帧或点阵帧），这里只负责按频率往串口写；
        # 没有 GUI（网页版 / GUI 卡住）时自己按当前页渲染文本帧兜底。
        fr = SER.get("frame")
        if fr and (time.monotonic() - SER.get("frame_at", 0.0)) < 1.0:
            payload = fr
        else:
            idx = tick_page(d, stale)
            page = pages[min(idx, len(pages) - 1)]
            payload = frame_text(render_page(page, d, stale))
        try:
            SER["ser"].write(payload)
            SER["sent"] += 1
        except Exception as e:          # noqa: BLE001
            SER["err"] = "写入失败: %s" % e
            try:
                SER["ser"].close()
            except Exception:           # noqa: BLE001
                pass
            SER["ser"] = None
            time.sleep(max(0.05, 1.0 / hz))
            continue

        # 顺手读板子的回执（每 2 秒一句 "#B 成功 失败 点阵在用"），
        # 界面能直接告诉你帧有没有被板子收下，不用靠猜；读失败不影响下发
        try:
            n = SER["ser"].in_waiting
            if n:
                chunk = SER["ser"].read(n).decode("utf-8", "ignore")
                buf = (SER.get("rxbuf") or "") + chunk
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    line = line.strip()
                    if line.startswith("#B "):
                        p = line[3:].split()
                        if len(p) >= 2:
                            SER["bmp_ok"] = int(p[0])
                            SER["bmp_bad"] = int(p[1])
                            SER["bmp_live"] = int(p[2]) if len(p) > 2 else 0
                SER["rxbuf"] = buf[-200:]
        except Exception:               # noqa: BLE001
            pass
        time.sleep(max(0.05, 1.0 / hz))


# ------------------------------------------------------------------ HTTP
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):          # 安静
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/", "/index.html"):
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if p == "/api/config":
            d, at = STATE.get()
            return self._send(200, json.dumps({
                "fields": [{"key": k, "label": l, "group": g} for k, l, g, _ in FIELDS],
                "conds": [{"key": k, "label": l, "thr": t} for k, l, t, _ in CONDS],
                "config": CFG,
                "mode": MODE,
                "serial": {"port": SER["port"], "on": SER["on"], "sent": SER["sent"], "err": SER["err"]},
            }, ensure_ascii=False))
        if p == "/api/state":
            d, at = STATE.get()
            age = int((time.monotonic() - at) * 1000) if at else 0
            stale = d is None or age > 2000
            pages = CFG.get("pages") or DEFAULT_CONFIG["pages"]
            idx = tick_page(d, stale)
            page = pages[min(idx, len(pages) - 1)]
            txt = render_page(page, d, stale)
            return self._send(200, json.dumps({
                "mode": MODE, "stale": stale, "age_ms": age,
                "idx": idx, "total": len(pages), "name": page.get("name") or page.get("title"),
                "why": PG["why"], "values": values(d), "page": txt,
                "serial_on": SER["on"], "sent": SER["sent"],
            }, ensure_ascii=False))
        if p == "/api/ports":
            try:
                from serial.tools import list_ports
                return self._send(200, json.dumps(
                    [{"dev": x.device, "desc": x.description} for x in list_ports.comports()],
                    ensure_ascii=False))
            except Exception as e:      # noqa: BLE001
                return self._send(200, json.dumps([], ensure_ascii=False))
        return self._send(404, "{}")

    def do_POST(self):
        global CFG, MODE
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:               # noqa: BLE001
            return self._send(400, json.dumps({"ok": False, "msg": "bad json"}))

        p = self.path.split("?")[0]
        if p == "/api/config":
            pages = body.get("pages")
            if isinstance(pages, list) and pages:
                clean = []
                for pg in pages[:8]:
                    clean.append({
                        "name": str(pg.get("name") or "页")[:12],
                        "title": str(pg.get("title") or "")[:40],
                        "big": str(pg.get("big") or "")[:40],
                        "unit": str(pg.get("unit") or "")[:12],
                        "l1": str(pg.get("l1") or "")[:64],
                        "l2": str(pg.get("l2") or "")[:64],
                        "cond": str(pg.get("cond") or ""),
                        "thr": float(pg.get("thr") or 0),
                    })
                with CFG_LOCK:
                    CFG["pages"] = clean
                    CFG["hz"] = max(2, min(30, float(body.get("hz") or 10)))
                    CFG["dwell_ms"] = max(0, min(10000, int(body.get("dwell_ms") or 1800)))
                save_cfg()
                PG["idx"] = min(PG["idx"], len(clean) - 1)
            return self._send(200, json.dumps({"ok": True}, ensure_ascii=False))
        if p == "/api/reset":
            with CFG_LOCK:
                CFG = json.loads(json.dumps(DEFAULT_CONFIG))
            save_cfg()
            return self._send(200, json.dumps({"ok": True, "config": CFG}, ensure_ascii=False))
        if p == "/api/serial":
            port = body.get("port")
            on = bool(body.get("on"))
            if on:
                SER["port"] = port or SER["port"]
                SER["on"] = True
                SER["err"] = ""
            else:
                SER["on"] = False
                try:
                    if SER["ser"]:
                        SER["ser"].close()
                except Exception:       # noqa: BLE001
                    pass
                SER["ser"] = None
            return self._send(200, json.dumps(
                {"ok": True, "on": SER["on"], "port": SER["port"], "err": SER["err"]},
                ensure_ascii=False))
        return self._send(404, "{}")


# ------------------------------------------------------------------ 页面
PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>SC 遥测工作室</title>
<style>
:root{--bg:#0b0f14;--panel:#121821;--line:#1f2a37;--txt:#dbe6f2;--dim:#7d8ea3;--acc:#4fd1c5;--warn:#f0a03c}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--txt);font:13px/1.5 "Microsoft YaHei",system-ui,sans-serif}
header{display:flex;align-items:center;gap:14px;padding:10px 14px;border-bottom:1px solid var(--line);background:#0e131a;position:sticky;top:0;z-index:5;flex-wrap:wrap}
h1{font-size:15px;margin:0;font-weight:600;letter-spacing:.5px;white-space:nowrap}
.pill{font-size:11px;padding:2px 8px;border-radius:10px;border:1px solid var(--line);color:var(--dim);white-space:nowrap}
.pill:empty{display:none}
.pill.live{color:#7ee787;border-color:#2a4d3a;background:#0f1a15}
.pill.mock{color:var(--warn);border-color:#4d3a2a;background:#1a150f}
.pill.stale{color:#ff7b72;border-color:#4d2a2a;background:#1a0f0f}
.sp{flex:1}
select,input,button{background:#0b1017;color:var(--txt);border:1px solid var(--line);border-radius:6px;padding:5px 8px;font:12px/1.3 inherit;outline:none;max-width:100%}
input:focus,select:focus{border-color:var(--acc)}
button{cursor:pointer}
button:hover{border-color:var(--acc)}
button.on{background:#13302c;border-color:var(--acc);color:#a7f3ea}
main{display:flex;flex-wrap:wrap;gap:12px;padding:12px;align-items:flex-start}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:10px}
#fields{flex:1 1 230px;max-width:290px;max-height:calc(100vh - 96px);overflow:auto;order:1}
#edcard{flex:3 1 400px;min-width:330px;order:3}
#pv{flex:1 1 330px;max-width:440px;order:2}
#ports{max-width:200px}
@media (max-width:1120px){
  #pv{order:-1;flex:1 1 100%;max-width:none}
  #pv canvas{max-width:360px}
  #fields{max-height:none}
}
.card h2{font-size:12px;color:var(--dim);margin:0 0 8px;font-weight:600;letter-spacing:1px}
.grp{color:var(--acc);font-size:11px;margin:8px 0 4px;opacity:.85}
.f{display:flex;justify-content:space-between;gap:6px;padding:3px 6px;border-radius:5px;cursor:pointer}
.f:hover{background:#182231}
.f b{font-weight:400;color:var(--dim)}
.f span{font-variant-numeric:tabular-nums;color:#e6f1ff}
.pg{display:flex;align-items:center;gap:6px;padding:6px;border-radius:7px;border:1px solid transparent;cursor:pointer}
.pg:hover{background:#182231}
.pg.sel{border-color:var(--acc);background:#12211f}
.pg .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis}
.pg .cd{font-size:11px;color:var(--dim)}
.pg button{padding:1px 6px;font-size:11px}
.lab{color:var(--dim);font-size:11px;margin:8px 0 3px;display:flex;justify-content:space-between;gap:6px}
.lab i{font-style:normal;color:#5f7186;white-space:nowrap}
input.w{width:100%}
.row{display:flex;gap:8px;flex-wrap:wrap}
.row>div{flex:1 1 120px;min-width:0}
canvas{width:100%;max-width:400px;height:auto;aspect-ratio:2/1;image-rendering:pixelated;background:#000;border:1px solid var(--line);border-radius:4px;display:block;margin:0 auto}
.cap{text-align:center;color:var(--dim);font-size:11px;margin-top:6px}
.kv{display:flex;justify-content:space-between;font-size:11px;color:var(--dim);padding:1px 0}
.kv b{color:var(--txt);font-weight:400}
.hint{color:#5f7186;font-size:11px;line-height:1.7;margin-top:8px}
code{background:#0b1017;border:1px solid var(--line);border-radius:4px;padding:0 4px;color:#9ad}
</style></head>
<body>
<header>
  <h1>SC 遥测工作室</h1>
  <span id="pill" class="pill">连接中</span>
  <span id="pageinfo" class="pill">—</span>
  <span class="sp"></span>
  <select id="ports"><option value="">（选串口）</option></select>
  <button id="brefresh">刷新</button>
  <button id="bdown">下发到屏幕</button>
  <span id="serr" class="pill"></span>
</header>

<main>
  <aside class="card" id="fields"><h2>全部遥测字段 · 点一下插入</h2><div id="flist"></div>
    <div class="hint">模板里写 <code>{speed}</code>，渲染时替换成当前值。点字段会插到刚才编辑的那个框里。</div>
  </aside>

  <section class="card" id="edcard">
    <h2>页面编排（从上到下 = 抢占优先级）</h2>
    <div id="plist"></div>
    <div style="margin-top:8px;display:flex;gap:8px">
      <button id="badd">＋ 新增一页</button>
      <button id="breset">恢复默认</button>
      <span style="flex:1"></span>
      <label style="color:#7d8ea3;font-size:11px">刷新
        <input id="hz" type="number" min="2" max="30" style="width:56px"> Hz
      </label>
      <label style="color:#7d8ea3;font-size:11px">驻留
        <input id="dwell" type="number" min="0" max="10000" step="100" style="width:70px"> ms
      </label>
    </div>

    <hr style="border:0;border-top:1px solid #1f2a37;margin:14px 0">
    <h2 id="etitle">编辑本页</h2>
    <div class="lab">页名（只在软件里显示）<i id="wname"></i></div>
    <input id="f_name" class="w">
    <div class="row">
      <div><div class="lab">标题 <i id="wtitle"></i></div><input id="f_title" class="w"></div>
      <div><div class="lab">切页条件</div><select id="f_cond" class="w"></select></div>
      <div><div class="lab">阈值 <i></i></div><input id="f_thr" class="w" type="number"></div>
    </div>
    <div class="row">
      <div><div class="lab">大字 <i id="wbig"></i></div><input id="f_big" class="w"></div>
      <div><div class="lab">单位 <i id="wunit"></i></div><input id="f_unit" class="w"></div>
    </div>
    <div class="lab">第一行 <i id="wl1"></i></div>
    <input id="f_l1" class="w">
    <div class="lab">第二行 <i id="wl2"></i></div>
    <input id="f_l2" class="w">
    <div class="hint">
      标题最长 10 个汉字；信息行最多 21 个半角字符（汉字算 2 个）。超了真机会被裁掉。<br>
      条件按列表顺序判定，先命中先显示；没有条件的页作为兜底。
    </div>
  </section>

  <aside class="card" id="pv">
    <h2>128×64 实时预览</h2>
    <canvas id="cv" width="128" height="64"></canvas>
    <div class="cap" id="cap">SSD1306 128×64 · 模拟真机点阵</div>
    <div id="kv" style="margin-top:10px"></div>
    <div class="hint" id="tip"></div>
  </aside>
</main>

<script>
(() => {
  const QS = new URLSearchParams(location.search);
  const cv = document.getElementById('cv'), ctx = cv.getContext('2d', {willReadFrequently: true});
  const $ = id => document.getElementById(id);
  let FIELDS = [], CONDS = [], CFG = {pages: []}, SEL = 0, LAST = null, FOCUS = null, SENT = -1;

  // ---------- 5x7 点阵字体（与真机 U8g2 观感一致） ----------
  const FONT = {
    ' ':[0,0,0,0,0,0,0],'0':[0x0E,0x11,0x13,0x15,0x19,0x11,0x0E],'1':[0x04,0x0C,0x04,0x04,0x04,0x04,0x0E],
    '2':[0x0E,0x11,0x01,0x02,0x04,0x08,0x1F],'3':[0x1F,0x02,0x04,0x02,0x01,0x11,0x0E],'4':[0x02,0x06,0x0A,0x12,0x1F,0x02,0x02],
    '5':[0x1F,0x10,0x1E,0x01,0x01,0x11,0x0E],'6':[0x06,0x08,0x10,0x1E,0x11,0x11,0x0E],'7':[0x1F,0x01,0x02,0x04,0x08,0x08,0x08],
    '8':[0x0E,0x11,0x11,0x0E,0x11,0x11,0x0E],'9':[0x0E,0x11,0x11,0x0F,0x01,0x02,0x0C],
    'A':[0x0E,0x11,0x11,0x1F,0x11,0x11,0x11],'B':[0x1E,0x11,0x11,0x1E,0x11,0x11,0x1E],'C':[0x0E,0x11,0x10,0x10,0x10,0x11,0x0E],
    'D':[0x1C,0x12,0x11,0x11,0x11,0x12,0x1C],'E':[0x1F,0x10,0x10,0x1E,0x10,0x10,0x1F],'F':[0x1F,0x10,0x10,0x1E,0x10,0x10,0x10],
    'G':[0x0E,0x11,0x10,0x17,0x11,0x11,0x0F],'H':[0x11,0x11,0x11,0x1F,0x11,0x11,0x11],'I':[0x0E,0x04,0x04,0x04,0x04,0x04,0x0E],
    'J':[0x07,0x02,0x02,0x02,0x02,0x12,0x0C],'K':[0x11,0x12,0x14,0x18,0x14,0x12,0x11],'L':[0x10,0x10,0x10,0x10,0x10,0x10,0x1F],
    'M':[0x11,0x1B,0x15,0x15,0x11,0x11,0x11],'N':[0x11,0x11,0x19,0x15,0x13,0x11,0x11],'O':[0x0E,0x11,0x11,0x11,0x11,0x11,0x0E],
    'P':[0x1E,0x11,0x11,0x1E,0x10,0x10,0x10],'Q':[0x0E,0x11,0x11,0x11,0x15,0x12,0x0D],'R':[0x1E,0x11,0x11,0x1E,0x14,0x12,0x11],
    'S':[0x0F,0x10,0x10,0x0E,0x01,0x01,0x1E],'T':[0x1F,0x04,0x04,0x04,0x04,0x04,0x04],'U':[0x11,0x11,0x11,0x11,0x11,0x11,0x0E],
    'V':[0x11,0x11,0x11,0x11,0x11,0x0A,0x04],'W':[0x11,0x11,0x11,0x15,0x15,0x1B,0x11],'X':[0x11,0x11,0x0A,0x04,0x0A,0x11,0x11],
    'Y':[0x11,0x11,0x0A,0x04,0x04,0x04,0x04],'Z':[0x1F,0x01,0x02,0x04,0x08,0x10,0x1F],
    'a':[0x00,0x00,0x0E,0x01,0x0F,0x11,0x0F],'b':[0x10,0x10,0x1E,0x11,0x11,0x11,0x1E],'c':[0x00,0x00,0x0E,0x11,0x10,0x11,0x0E],
    'd':[0x01,0x01,0x0F,0x11,0x11,0x11,0x0F],'e':[0x00,0x00,0x0E,0x11,0x1F,0x10,0x0E],'f':[0x06,0x09,0x08,0x1C,0x08,0x08,0x08],
    'g':[0x00,0x00,0x0F,0x11,0x0F,0x01,0x0E],'h':[0x10,0x10,0x1E,0x11,0x11,0x11,0x11],'i':[0x04,0x00,0x0C,0x04,0x04,0x04,0x0E],
    'j':[0x02,0x00,0x06,0x02,0x02,0x12,0x0C],'k':[0x10,0x10,0x12,0x14,0x18,0x14,0x12],'l':[0x0C,0x04,0x04,0x04,0x04,0x04,0x0E],
    'm':[0x00,0x00,0x1A,0x15,0x15,0x11,0x11],'n':[0x00,0x00,0x1E,0x11,0x11,0x11,0x11],'o':[0x00,0x00,0x0E,0x11,0x11,0x11,0x0E],
    'p':[0x00,0x00,0x1E,0x11,0x1E,0x10,0x10],'q':[0x00,0x00,0x0F,0x11,0x0F,0x01,0x01],'r':[0x00,0x00,0x16,0x19,0x10,0x10,0x10],
    's':[0x00,0x00,0x0F,0x10,0x0E,0x01,0x1E],'t':[0x08,0x08,0x1C,0x08,0x08,0x09,0x06],'u':[0x00,0x00,0x11,0x11,0x11,0x13,0x0D],
    'v':[0x00,0x00,0x11,0x11,0x11,0x0A,0x04],'w':[0x00,0x00,0x11,0x11,0x15,0x15,0x0A],'x':[0x00,0x00,0x11,0x0A,0x04,0x0A,0x11],
    'y':[0x00,0x00,0x11,0x11,0x0F,0x01,0x0E],'z':[0x00,0x00,0x1F,0x02,0x04,0x08,0x1F],
    '.':[0,0,0,0,0,0x0C,0x0C],',':[0,0,0,0,0x0C,0x04,0x08],':':[0,0x0C,0x0C,0,0x0C,0x0C,0],
    '-':[0,0,0,0x1F,0,0,0],'_':[0,0,0,0,0,0,0x1F],'/':[0x01,0x01,0x02,0x04,0x08,0x10,0x10],
    '%':[0x11,0x13,0x02,0x04,0x08,0x19,0x11],'+':[0,0x04,0x04,0x1F,0x04,0x04,0],'=':[0,0,0x1F,0,0x1F,0,0],
    '!':[0x04,0x04,0x04,0x04,0x04,0,0x04],'?':[0x0E,0x11,0x01,0x02,0x04,0,0x04],
    '(':[0x02,0x04,0x08,0x08,0x08,0x04,0x02],')':[0x08,0x04,0x02,0x02,0x02,0x04,0x08],
    '<':[0x02,0x04,0x08,0x10,0x08,0x04,0x02],'>':[0x08,0x04,0x02,0x01,0x02,0x04,0x08],
    '*':[0,0x04,0x15,0x0E,0x15,0x04,0],'#':[0x0A,0x0A,0x1F,0x0A,0x1F,0x0A,0x0A],
    '°':[0x0C,0x12,0x12,0x0C,0,0,0]
  };
  const GW=6, GH=7, CW=12;
  const isCJK = ch => ch.charCodeAt(0) > 0x2E7F;
  const glyphOf = ch => FONT[ch] || FONT[ch.toUpperCase()] || FONT['?'];

  function drawGlyph(ch,x,y,sc=1){
    const g=glyphOf(ch);
    for(let r=0;r<GH;r++){const bits=g[r]; if(!bits)continue;
      for(let c=0;c<5;c++) if(bits&(0x10>>c)) ctx.fillRect(x+c*sc,y+r*sc,sc,sc);}
  }
  function drawText(s,x,y,sc=1){ let cx=x; for(const ch of String(s==null?'':s)){ drawGlyph(ch,cx,y,sc); cx+=GW*sc; } return cx; }
  const textW=(s,sc=1)=>String(s==null?'':s).length*GW*sc;
  function drawLine(s,x,baseY,sc=1){
    let cx=x;
    for(const ch of String(s==null?'':s)){
      if(isCJK(ch)){ ctx.font=(12*sc)+'px "NSimSun",SimSun,"Microsoft YaHei",sans-serif';
        ctx.textBaseline='alphabetic'; ctx.fillText(ch,cx,baseY); cx+=CW*sc; }
      else { drawGlyph(ch,cx,baseY-GH*sc,sc); cx+=GW*sc; }
    }
    return cx;
  }
  const lineW=(s,sc=1)=>{ let w=0; for(const ch of String(s==null?'':s)) w+=isCJK(ch)?CW*sc:GW*sc; return w; };

  function paint(o){
    ctx.clearRect(0,0,128,64); ctx.fillStyle='#fff';
    drawLine(o.title,0,13);                     // 真机 12；浏览器字体顶边会被裁 1px，故下移 1
    const bigEnd=drawText(o.big,0,15,3);        // 大字占 15..36，对应 logisoso24 基线 36
    if(o.unit) drawLine(o.unit,bigEnd+3,36);
    drawLine(o.l1,0,49);
    drawLine(o.l2,0,62);
    const img=ctx.getImageData(0,0,128,64), px=img.data;
    for(let i=0;i<px.length;i+=4){
      if(px[i+3]>90){ px[i]=0xc9; px[i+1]=0xf7; px[i+2]=0xff; px[i+3]=255; } else px[i+3]=0;
    }
    ctx.putImageData(img,0,0);
  }

  // ---------- 字段/条件面板 ----------
  function buildFields(){
    const box=$('flist'); box.innerHTML='';
    const groups=[];
    FIELDS.forEach(f=>{ let g=groups.find(x=>x.name===f.group); if(!g){g={name:f.group,items:[]};groups.push(g);} g.items.push(f); });
    groups.forEach(g=>{
      const h=document.createElement('div'); h.className='grp'; h.textContent=g.name; box.appendChild(h);
      g.items.forEach(f=>{
        const d=document.createElement('div'); d.className='f'; d.dataset.k=f.key;
        d.innerHTML=`<b>${f.label}</b><span id="v_${f.key}">—</span>`;
        d.onclick=()=>insert('{'+f.key+'}');
        box.appendChild(d);
      });
    });
  }
  function insert(txt){
    const el=FOCUS && document.activeElement===FOCUS ? FOCUS : $('f_l1');
    const s=el.selectionStart??el.value.length, e=el.selectionEnd??s;
    el.value=el.value.slice(0,s)+txt+el.value.slice(e);
    el.focus(); el.selectionStart=el.selectionEnd=s+txt.length;
    onEdit();
  }

  // ---------- 页面列表 ----------
  function buildList(){
    const box=$('plist'); box.innerHTML='';
    CFG.pages.forEach((p,i)=>{
      const d=document.createElement('div'); d.className='pg'+(i===SEL?' sel':'');
      const cond=CONDS.find(c=>c.key===(p.cond||''))||{label:'默认'};
      const thr=(CONDS.find(c=>c.key===(p.cond||''))||{}).thr ? ' '+p.thr : '';
      d.innerHTML=`<span class="nm">${i+1}. ${p.name||'页'}<div class="cd">${cond.label}${thr}</div></span>`;
      const up=document.createElement('button'); up.textContent='↑'; up.onclick=e=>{e.stopPropagation();mv(i,-1);};
      const dn=document.createElement('button'); dn.textContent='↓'; dn.onclick=e=>{e.stopPropagation();mv(i,1);};
      const cp=document.createElement('button'); cp.textContent='⧉'; cp.onclick=e=>{e.stopPropagation();dup(i);};
      const dl=document.createElement('button'); dl.textContent='✕'; dl.onclick=e=>{e.stopPropagation();del(i);};
      d.append(up,dn,cp,dl);
      d.onclick=()=>{ SEL=i; buildList(); fillForm(); };
      box.appendChild(d);
    });
  }
  function mv(i,dir){ const j=i+dir; if(j<0||j>=CFG.pages.length)return; const a=CFG.pages; [a[i],a[j]]=[a[j],a[i]]; SEL=j; push(); }
  function dup(i){ CFG.pages.splice(i+1,0,JSON.parse(JSON.stringify(CFG.pages[i]))); SEL=i+1; push(); }
  function del(i){ if(CFG.pages.length<=1)return; CFG.pages.splice(i,1); SEL=Math.max(0,SEL-1); push(); }

  // ---------- 编辑表单 ----------
  const FRM={name:'f_name',title:'f_title',big:'f_big',unit:'f_unit',l1:'f_l1',l2:'f_l2'};
  function fillForm(){
    const p=CFG.pages[SEL]||{}; 
    $('etitle').textContent=`编辑第 ${SEL+1} 页`;
    Object.entries(FRM).forEach(([k,id])=>{ $(id).value=p[k]||''; });
    $('f_cond').value=p.cond||''; $('f_thr').value=p.thr||0;
    measure();
  }
  function subst(s){
    return String(s||'').replace(/\{([a-z_]+)\}/g,(m,k)=>{
      const v = LAST && LAST.values ? LAST.values[k] : undefined;
      return (v===undefined||v===null) ? m : v;
    });
  }
  function measure(){
    // 按"渲染后的实际字宽"算，模板里的 {xxx} 先替换成当前值
    const w=s=>{ let n=0; for(const ch of subst(s)) n+=isCJK(ch)?2:1; return n; };
    const set=(id,txt)=>{ const el=$(id); if(!el)return; const n=txt; el.textContent=n;
      el.style.color = (parseInt(n.split('/')[0])>parseInt(n.split('/')[1])) ? '#ff7b72' : '#5f7186'; };
    set('wtitle',w($('f_title').value)+'/20');
    set('wbig',  w($('f_big').value)+'/8');
    set('wunit', w($('f_unit').value)+'/5');
    set('wl1',   w($('f_l1').value)+'/21');
    set('wl2',   w($('f_l2').value)+'/21');
  }
  function onEdit(){
    const p=CFG.pages[SEL]; if(!p)return;
    Object.entries(FRM).forEach(([k,id])=>{ p[k]=$(id).value; });
    p.cond=$('f_cond').value; p.thr=parseFloat($('f_thr').value||0);
    measure(); buildList(); schedule();
  }
  let timer=null;
  function schedule(){ clearTimeout(timer); timer=setTimeout(push,350); }
  async function push(){
    await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({pages:CFG.pages,hz:CFG.hz,dwell_ms:CFG.dwell_ms})});
  }

  // ---------- 拉取 ----------
  async function boot(){
    const r=await fetch('/api/config',{cache:'no-store'}); const j=await r.json();
    FIELDS=j.fields; CONDS=j.conds; CFG=j.config;
    $('hz').value=CFG.hz||10; $('dwell').value=CFG.dwell_ms||1800;
    $('f_cond').innerHTML=CONDS.map(c=>`<option value="${c.key}">${c.label}</option>`).join('');
    buildFields(); buildList(); fillForm();
    Object.keys(FRM).forEach(k=>{
      const el=$(FRM[k]);
      el.addEventListener('focus',()=>FOCUS=el);
      el.addEventListener('input',onEdit);
    });
    $('f_cond').onchange=onEdit;
    $('f_thr').oninput=onEdit;
    $('hz').onchange=()=>{ CFG.hz=parseFloat($('hz').value)||10; push(); };
    $('dwell').onchange=()=>{ CFG.dwell_ms=parseInt($('dwell').value)||1800; push(); };
    $('badd').onclick=()=>{ CFG.pages.push({name:'新页',title:'新页',big:'{speed}',unit:'km/h',l1:'',l2:'',cond:'',thr:0}); SEL=CFG.pages.length-1; push(); };
    $('breset').onclick=async()=>{ if(!confirm('恢复默认四页？'))return;
      const r2=await fetch('/api/reset',{method:'POST'}); const j2=await r2.json(); CFG=j2.config; SEL=0; buildList(); fillForm(); };
    await loadPorts();
    tick();
  }

  async function loadPorts(){
    const r=await fetch('/api/ports',{cache:'no-store'}); const list=await r.json();
    const sel=$('ports'); sel.innerHTML=list.map(p=>`<option value="${p.dev}">${p.dev} · ${p.desc}</option>`).join('')||'<option value="">（没有串口）</option>';
    const cfg=await (await fetch('/api/config')).json();
    if(cfg.serial&&cfg.serial.port){ sel.value=cfg.serial.port; }
    setDown(!!(cfg.serial&&cfg.serial.on));
  }
  $('brefresh').onclick=loadPorts;
  function setDown(on){ $('bdown').classList.toggle('on',on); $('bdown').textContent=on?'下发中 · 点击停止':'下发到屏幕'; }
  $('bdown').onclick=async()=>{
    const on=!$('bdown').classList.contains('on');
    const port=$('ports').value;
    if(on&&!port){ $('serr').textContent='先选串口'; return; }
    const r=await fetch('/api/serial',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({port:port,on:on})});
    const j=await r.json(); setDown(j.on);
    $('serr').textContent=j.err||'';
  };

  // ---------- 主循环 ----------
  async function tick(){
    try{
      const r=await fetch('/api/state',{cache:'no-store'}); LAST=await r.json();
    }catch(e){ }
    if(LAST){
      const s=LAST;
      $('pill').className='pill '+(s.stale?'stale':(s.mode==='mock'?'mock':'live'));
      $('pill').textContent=s.stale?'NO DATA':(s.mode==='mock'?'MOCK 假数据':'LIVE 游戏数据');
      $('pageinfo').textContent=`第 ${s.idx+1}/${s.total} 页 · ${s.name||''} · ${s.why||''}`;
      $('serr').textContent = s.serial_on ? ('已发 '+s.sent+' 帧') : '';
      paint(s.page);
      const v=s.values||{};
      FIELDS.forEach(f=>{ const el=document.getElementById('v_'+f.key); if(el) el.textContent=v[f.key]??'—'; });
      const kv=[['速度',v.speed+' km/h'],['高度',v.alt+' m'],['船体/护盾',v.hull+'% / '+v.shield+'%'],
                ['量子',v.qt+' · '+v.qt_spool+'%'],['帧率/延迟',v.fps+' / '+v.ping+' ms'],['心率',v.hr]];
      $('kv').innerHTML=kv.map(([k,x])=>`<div class="kv"><span>${k}</span><b>${x}</b></div>`).join('');
      $('tip').textContent = s.stale ? '没有数据：检查桥接是否在跑、游戏是否开着。'
        : '这条线=真机现在显示的内容，改左边任一输入框都会立刻重绘。';
      measure();
    }
    setTimeout(tick,100);
  }
  boot();
})();
</script>
</body></html>"""


# ------------------------------------------------------------------ 入口
class Studio(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 上 SO_REUSEADDR 会让第二个进程也能绑同一端口（互相打架），这里必须关掉
    allow_reuse_address = False


def _read_passphrase(a):
    if a.passphrase:
        return a.passphrase.strip()
    p = a.passphrase_file
    if not os.path.isabs(p):
        p = os.path.join(APP_DIR, p)
    if os.path.exists(p):
        try:
            return open(p, encoding="utf-8-sig").read().strip()
        except Exception as e:      # noqa: BLE001
            print("[cfg] 口令文件读不出来: %s" % e, flush=True)
    return ""


def main():
    global MODE
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8124, help="网页端口，默认 8124")
    ap.add_argument("--mock", action="store_true", help="用假数据（不连游戏）")
    ap.add_argument("--live", action="store_true", help="强制连游戏（缺口令会退回假数据）")
    ap.add_argument("--serial", default=None, help="如 COM3；启动后默认开始下发")
    ap.add_argument("--passphrase", default=None)
    ap.add_argument("--passphrase-file", default="passphrase.txt")
    ap.add_argument("--addr", default="127.0.0.1:2942")
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()

    load_cfg()

    pw = "" if a.mock else _read_passphrase(a)
    if pw and bridge is not None and hasattr(bridge, "stream_worker"):
        MODE = "live"
        bridge.STATE = STATE          # 让 bridge 的采集线程写进本程序的 Store
        bridge.MODE = "live"
        threading.Thread(target=bridge.stream_worker, args=(a.addr, pw, False), daemon=True).start()
        print("[live] 连接 %s" % a.addr, flush=True)
    else:
        MODE = "mock"
        threading.Thread(target=mock_worker, daemon=True).start()
        if not a.mock:
            print("[mock] 没找到 passphrase.txt，先用假数据（60 秒演一轮：巡航→量子→挨打→掉帧→着陆）", flush=True)
            print("[mock] 想接真数据：游戏内 Options > Comms, FOIP, VR & Head Tracking 复制口令，"
                  "存到 %s" % os.path.join(APP_DIR, "passphrase.txt"), flush=True)
        else:
            print("[mock] 假数据（60 秒演一轮：巡航→量子→挨打→掉帧→着陆）", flush=True)

    threading.Thread(target=serial_worker, daemon=True).start()

    if a.serial:
        SER["port"] = a.serial
        SER["on"] = True

    srv = None
    url = "http://127.0.0.1:%d/" % a.port
    for _ in range(2):
        try:
            srv = Studio(("127.0.0.1", a.port), Handler)
            break
        except OSError as e:      # 端口被占：多半是自己已经开了一个
            print("[studio] %s 已被占用（%s）——大概已经开着一个上位机了，直接打开现有窗口" % (a.port, e), flush=True)
            if not a.no_open:
                import webbrowser
                webbrowser.open(url)
            return 0
    print("[studio] %s" % url, flush=True)
    if not a.no_open:
        import webbrowser
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
