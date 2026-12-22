#!/usr/bin/env python
"""
Star Citizen -> ESP32 遥测桥接
从游戏本地 gRPC 服务 (127.0.0.1:2942) 读遥测帧，压成 82 字节定长包，
经串口发给 ESP32。ESP32 侧无需 gRPC/HTTP2/Protobuf 能力。

用法:
  python bridge.py                          # 从 passphrase.txt 读口令
  python bridge.py --serial COM5            # 指定串口
  python bridge.py --print --no-serial      # 只在控制台看数值（调参用）
  python bridge.py --list-ports             # 列出串口

口令获取: 游戏内 Options > Comms, FOIP, VR & Head Tracking > Game Telemetry Passphrase
"""

import argparse
import math
import os
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "gen"))

import grpc
from sc.game.telemetry.v1 import api_pb2, api_pb2_grpc   # noqa: E402

# ---------------------------------------------------------------- 线协议
# 与 esp32/esp32_telemetry/esp32_telemetry.ino 里的偏移表必须一致
MAGIC = b"SC"
VERSION = 1
FRAME_LEN = 82

FMT_BODY = "<2sBBHBB" + "f" * 17 + "I"      # 80 字节
FMT = FMT_BODY + "H"                        # + crc = 82 字节
FRAME_LEN = struct.calcsize(FMT)
assert struct.calcsize(FMT_BODY) == 80, struct.calcsize(FMT_BODY)
assert FRAME_LEN == 82, FRAME_LEN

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

MODE_BITS = {
    1: FLAG_MODE_NAV,
    2: FLAG_MODE_SCM,
    3: FLAG_MODE_STEALTH,
}


def crc16_ccitt(data: bytes, crc: int = 0xFFFF) -> int:
    """CRC16-CCITT-FALSE, poly 0x1021, init 0xFFFF —— 与固件同算法"""
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def ratio(value, default=0.0):
    return float(value) if value is not None else default


# ---------------------------------------------------------------- 官方枚举 → 中文
DEPLOY_NAMES = {0: "未知", 1: "收起", 2: "展开中", 3: "展开", 4: "收起中"}
VEHICLE_TYPE_NAMES = {0: "未知", 1: "飞船", 2: "地面车", 3: "悬浮车", 4: "船"}
MASTER_MODE_NAMES = {0: "未知", 1: "NAV", 2: "SCM", 3: "隐蔽"}
LOCO_NAMES = {0: "未知", 1: "步行", 2: "EVA", 3: "坐姿"}
CREW_NAMES = {0: "未知", 1: "驾驶员", 2: "炮手", 3: "乘员"}
OP_NAMES = {0: "未知", 1: "无", 2: "飞行", 3: "战斗", 4: "炮塔", 5: "导弹",
            6: "扫描", 7: "采矿", 8: "量子导航", 9: "加油", 11: "打捞"}
QT_NAMES = {0: "未知", 1: "关闭", 2: "待机", 3: "校准", 4: "跃迁", 5: "冷却"}
GAME_STATE_NAMES = {0: "未知", 1: "主菜单", 2: "加载中", 3: "游戏中"}
DOOR_NAMES = {0: "未知", 1: "开", 2: "关"}
LOCK_NAMES = {0: "未知", 1: "未锁", 2: "上锁"}
ANN_NAMES = {0: "未知", 1: "正常", 2: "关", 3: "次闪", 4: "次亮", 5: "主闪", 6: "主亮"}
ANN_RANK = {1: 0, 2: 0, 3: 1, 4: 2, 5: 3, 6: 4, 0: 0}


def _blank():
    """一帧遥测的完整字段表（官方 types.proto 全量），缺的保持默认值"""
    return dict(
        # 协议 / 调试
        flags=0, seq=0, game_time=0, fps=0.0, ping=0.0,
        gunfire=0.0, shaker=0.0,
        # 飞行仪表
        speed=0.0, alt=0.0, radar_alt=0.0, heading=0.0, g=0.0, g_max=0.0,
        vspeed=0.0, atmos=0.0, h_fuel=0.0, q_fuel=0.0,
        # 舰船
        ship_name="", ship_class="", ship_maker="", ship_type="",
        hull=0.0, shield=0.0, shield_faces=0, lights=False,
        doors="", doors_lock="", mode="", mode_spool=False,
        gear="", land="", vtol="", transform="",
        boost=0.0, boost_out=0.0, boost_on=False, boost_crit=False,
        # 电源
        power_on=0, power_plant=False, engines=False, pwr_weapons=False,
        coolers=False, life_support=False, grav_gen=False, sensors=False,
        shield_gen=False, shield_emit=False,
        # 告示牌
        ann_pwr="", ann_wpn="", ann_thr="", ann_shld="", ann_cool="",
        ann_qdrv="", ann_radr="", ann_prox="", ann_hit="", ann_misl="",
        ann_worst="",
        # 飞行辅助
        ifcs_coupled="", ifcs_esp="", ifcs_gcomp="", ifcs_gsafe="", ifcs_cruise="",
        ifcs_limit="", ifcs_prox="", ifcs_prox_land="", ifcs_stab="", ifcs_core="",
    ifcs_command="",
        ifcs_wind="", gsafe_boost=False, hud_scm=False, hud_nav=False,
        hud_labels=False, course_pred=False, light_amp=False, turret_amp=False,
        # 量子
        qt_state=0, qt_spool=0.0, qt_calib=0.0, qt_eta=0.0, qt_dist=0.0, qt_dest="",
        # 武器
        wpn_ready=0, wpn_total=0, wpn_power=0, wpn_name="", wpn_preset="",
        wpn_preset_no=0, cm_decoy=0, cm_noise=0, gimbal=False, lag_pip=False,
         wpn_stagger=False, wpn_prec=False, wpn_single_pip=False, wpn_pip_fade=False,
         wpn_magnified=False,
        # 生命
        hp=0.0, oxygen=0.0, hunger=0.0, thirst=0.0, body_temp=0.0,
        hr=0.0, pressure=0.0, gravity=0.0, intox=0,
        # 环境
        ext_temp=0.0, radiation=0.0, breathable=False,
        # 角色
        player="", locomotion="", crew="", seat="", uec=0, operator="",
        loc="", loc_sys="", loc_deep="", jurisdiction="", armistice=False, crime=0,
        # 任务
        contract="", contract_obj="", contract_done=0, contract_total=0,
        contract_giver="", contract_left=0,
        # 游戏 / 性能
        game_state="", menu_open=False, game_mode="", shard="", shard_id="",
        universe_time=0, server_fps=0.0, hitch=0,
        frame_ms=0.0, main_ms=0.0, render_ms=0.0, gpu_ms=0.0,
        vram_used=0, vram_budget=0, loss=0.0, net_in=0, net_out=0,
    )


def _avail(a):
    """Availability{enabled, active} → 开 / 关 / 无"""
    try:
        if not a.enabled:
            return "无"
        return "开" if a.active else "关"
    except Exception:      # noqa: BLE001
        return "无"


def _ann(v):
    return ANN_NAMES.get(int(v), "?")


def _ratio(g):
    """Gauge{current,max} → 0..1"""
    try:
        return float(g.current) / float(g.max) if g.max else 0.0
    except Exception:      # noqa: BLE001
        return 0.0


def _hasf(m, name):
    try:
        return m.HasField(name)
    except Exception:      # noqa: BLE001
        return False


def extract(resp):
    """从一帧 TelemetryStreamResponse 取出扁平字段（官方 types.proto 全量）"""
    d = _blank()

    if _hasf(resp, "header"):
        d["seq"] = int(resp.header.sequence)
        d["game_time"] = int(resp.header.game_time_unix_ms)

    # ---------------- 游戏 / 调试
    if _hasf(resp, "game"):
        g = resp.game
        d["game_state"] = GAME_STATE_NAMES.get(int(g.state), "?")
        d["menu_open"] = bool(g.menu_open)
        d["game_mode"] = g.game_mode
        if _hasf(g, "debug"):
            dbg = g.debug
            d["fps"] = dbg.fps
            d["frame_ms"] = dbg.frame_time_ms
            d["main_ms"] = dbg.main_thread_ms
            d["render_ms"] = dbg.render_thread_ms
            d["gpu_ms"] = dbg.gpu_ms
            d["universe_time"] = int(dbg.universe_time_unix_ms)
            d["shard_id"] = dbg.shard_id
            d["shard"] = dbg.shard_name
            if _hasf(dbg, "vram"):
                d["vram_used"] = int(dbg.vram.used_mb)
                d["vram_budget"] = int(dbg.vram.budget_mb)
            if _hasf(dbg, "network"):
                n = dbg.network
                d["ping"] = n.ping_ms
                d["loss"] = n.packet_loss_percent
                d["net_in"] = int(n.bits_per_second_in)
                d["net_out"] = int(n.bits_per_second_out)
            if _hasf(dbg, "server"):
                s = dbg.server
                d["server_fps"] = s.fps
                d["hitch"] = int(s.hitch_count)

    # ---------------- 载具
    if _hasf(resp, "vehicle"):
        v = resp.vehicle.state
        d["ship_name"] = v.name
        d["ship_class"] = v.class_name
        d["ship_maker"] = v.manufacturer
        d["ship_type"] = VEHICLE_TYPE_NAMES.get(int(v.type), "?")
        d["lights"] = bool(v.lights_enabled)

        if _hasf(v, "doors"):
            d["doors"] = DOOR_NAMES.get(int(v.doors.open_state), "?")
            d["doors_lock"] = LOCK_NAMES.get(int(v.doors.lock_state), "?")

        if _hasf(v, "health"):
            d["hull"] = v.health
            if v.health < 0.25:
                d["flags"] |= FLAG_LOW_HULL

        if _hasf(v, "shields"):
            d["shield"] = v.shields.level
            d["shield_faces"] = len(v.shields.faces)      # faces 是每个护盾面的比例
            d["flags"] |= FLAG_SHIELDS

        if _hasf(v, "master_mode"):
            mm = v.master_mode
            d["mode"] = MASTER_MODE_NAMES.get(int(mm.mode), "?")
            d["mode_spool"] = bool(mm.spooled)
            d["flags"] |= MODE_BITS.get(mm.mode, 0)

        if _hasf(v, "power"):
            p = v.power
            d["power_plant"] = bool(p.powerplants)
            d["engines"] = bool(p.engines)
            d["pwr_weapons"] = bool(p.weapons)
            d["coolers"] = bool(p.coolers)
            d["life_support"] = bool(p.life_support)
            d["grav_gen"] = bool(p.gravity_generators)
            d["sensors"] = bool(p.sensors)
            d["shield_gen"] = bool(p.shield_generators)
            d["shield_emit"] = bool(p.shield_emitters)
            d["power_on"] = sum(1 for x in (d["power_plant"], d["engines"], d["pwr_weapons"],
                                            d["coolers"], d["life_support"], d["grav_gen"],
                                            d["sensors"], d["shield_gen"], d["shield_emit"]) if x)

        if _hasf(v, "annunciators"):
            a = v.annunciators
            pairs = (("ann_pwr", a.pwr), ("ann_wpn", a.wpn), ("ann_thr", a.thr),
                     ("ann_shld", a.shld), ("ann_cool", a.cool), ("ann_qdrv", a.qdrv),
                     ("ann_radr", a.radr), ("ann_prox", a.prox), ("ann_hit", a.hit),
                     ("ann_misl", a.misl))
            worst, worst_rank = "正常", -1
            for key, val in pairs:
                d[key] = _ann(val)
                r = ANN_RANK.get(int(val), 0)
                if r > worst_rank:
                    worst_rank, worst = r, d[key]
            d["ann_worst"] = worst

        if _hasf(v, "flight"):
            f = v.flight
            d["flags"] |= FLAG_IN_VEHICLE
            st = f.state
            d["land"] = "落地" if st.is_landed else "飞行"
            if st.is_landed:
                d["flags"] |= FLAG_LANDED
            d["gear"] = DEPLOY_NAMES.get(int(st.gear), "?")
            if int(st.gear) == 3:
                d["flags"] |= FLAG_GEAR_OUT
            d["vtol"] = DEPLOY_NAMES.get(int(st.vtol), "?")
            if int(st.vtol) == 3:
                d["flags"] |= FLAG_VTOL_OUT
            d["transform"] = DEPLOY_NAMES.get(int(st.transformation), "?")

            ins = f.instruments
            d["speed"] = ins.speed
            d["radar_alt"] = ins.radar_altitude
            d["heading"] = ins.heading
            d["vspeed"] = ins.vertical_speed_indicator
            d["atmos"] = ins.atmospheric_density
            d["h_fuel"] = ins.hydrogen_fuel
            d["q_fuel"] = ins.quantum_fuel
            if _hasf(ins, "altitude"):
                d["alt"] = ins.altitude
            b = ins.boost
            d["boost"] = b.reserves
            d["boost_out"] = b.output
            d["boost_on"] = bool(b.engaged)
            d["boost_crit"] = bool(b.critical)
            if b.critical:
                d["flags"] |= FLAG_BOOST_CRIT
            if b.engaged:
                d["flags"] |= FLAG_BOOST_ON
            if _hasf(ins, "g_meter"):
                d["g"] = ins.g_meter.current
                d["g_max"] = ins.g_meter.max
                if ins.g_meter.current >= 7.0:
                    d["flags"] |= FLAG_HIGH_G

            s = f.settings
            for key, field in (("ifcs_coupled", "ifcs_coupled"), ("ifcs_esp", "ifcs_esp"),
                               ("ifcs_gcomp", "ifcs_gravity_compensation"),
                               ("ifcs_gsafe", "ifcs_g_safe"), ("ifcs_cruise", "ifcs_cruise_mode"),
                               ("ifcs_limit", "ifcs_speed_limiter"),
                               ("ifcs_prox", "ifcs_proximity_assist"),
                               ("ifcs_prox_land", "ifcs_proximity_assist_landing"),
                               ("ifcs_stab", "ifcs_stability"), ("ifcs_core", "ifcs_core"),
                               ("ifcs_command", "ifcs_command_behaviour"),
                               ("ifcs_wind", "ifcs_wind_compensation")):
                if _hasf(s, field):
                    d[key] = _avail(getattr(s, field))
            d["gsafe_boost"] = bool(s.ifcs_g_safe_disabled_by_boost)
            d["hud_scm"] = bool(s.advanced_hud_enabled_scm)
            d["hud_nav"] = bool(s.advanced_hud_enabled_nav)
            d["hud_labels"] = bool(s.advanced_hud_labels)
            d["course_pred"] = bool(s.course_prediction)
            d["light_amp"] = bool(s.flight_light_amplification)

        if _hasf(v, "quantum_travel"):
            q = v.quantum_travel
            d["flags"] |= FLAG_QT_PRESENT
            d["qt_state"] = int(q.state)
            d["qt_spool"] = q.spool_ratio
            d["qt_calib"] = q.calibration_ratio
            d["qt_eta"] = q.eta_seconds
            d["qt_dist"] = q.remaining_distance_m
            if _hasf(q, "destination"):
                d["qt_dest"] = q.destination.display_name or q.destination.id
            if int(q.state) == 4:      # TRAVELING
                d["flags"] |= FLAG_QT_TRAVELING

    # ---------------- 武器
    if _hasf(resp, "weapons"):
        w = resp.weapons
        d["flags"] |= FLAG_WEAPONS
        d["wpn_total"] = len(w.weapons)
        d["wpn_ready"] = sum(1 for x in w.weapons if x.ready_to_fire)
        d["wpn_power"] = sum(1 for x in w.weapons if x.is_powered)
        d["wpn_name"] = w.weapons[0].name if len(w.weapons) else ""
        d["wpn_preset"] = w.preset_name
        d["wpn_preset_no"] = int(w.preset_index)
        for cm in w.countermeasures:
            if int(cm.type) == 1:
                d["cm_decoy"] = int(cm.amount)
            elif int(cm.type) == 2:
                d["cm_noise"] = int(cm.amount)
        if _hasf(w, "settings"):
            d["gimbal"] = bool(w.settings.gimbals_locked)
            d["lag_pip"] = bool(w.settings.use_lag_pips)
            st2 = w.settings
            for key, src in (("wpn_stagger", "staggered_fire"),
                             ("wpn_prec", "precision_lines"),
                             ("wpn_single_pip", "use_single_pips"),
                             ("wpn_pip_fade", "use_fading_pips"),
                             ("wpn_magnified", "magnified_ui")):
                if _hasf(st2, src):
                    d[key] = bool(getattr(st2, src))

    # ---------------- 角色
    if _hasf(resp, "actor"):
        a = resp.actor
        vit = a.vitals
        if _hasf(vit, "health"):
            d["hp"] = _ratio(vit.health)
        if _hasf(vit, "oxygen"):
            d["oxygen"] = _ratio(vit.oxygen)
        if _hasf(vit, "hunger"):
            d["hunger"] = _ratio(vit.hunger)
        if _hasf(vit, "thirst"):
            d["thirst"] = _ratio(vit.thirst)
        if _hasf(vit, "body_temperature"):
            d["body_temp"] = vit.body_temperature.current
        d["hr"] = vit.heart_rate
        d["pressure"] = vit.pressure
        d["gravity"] = vit.gravity
        d["intox"] = int(vit.intoxication_level)

        st = a.state
        d["player"] = st.player_name
        d["locomotion"] = LOCO_NAMES.get(int(st.locomotion), "?")
        d["crew"] = CREW_NAMES.get(int(st.crew_role), "?")
        d["seat"] = st.seat_name
        d["uec"] = int(st.uec_balance)
        d["operator"] = OP_NAMES.get(int(st.operator_mode), "?")
        d["crime"] = int(st.crime_stat)
        if _hasf(st, "location"):
            L = st.location
            parts = [x.display_name or x.id for x in L.hierarchy]
            parts = [p for p in parts if p]
            if parts:
                d["loc"] = " / ".join(parts)
                d["loc_sys"] = parts[0]
                d["loc_deep"] = parts[-1]
            if _hasf(L, "jurisdiction"):
                d["jurisdiction"] = L.jurisdiction.display_name or L.jurisdiction.id
            d["armistice"] = bool(L.armistice_zone)
        if _hasf(st, "tracked_contract"):
            c = st.tracked_contract.details
            d["contract"] = c.title
            d["contract_giver"] = c.giver_name
            d["contract_done"] = int(c.objectives_completed)
            d["contract_total"] = int(c.objectives_total)
            if _hasf(c, "current_objective"):
                d["contract_obj"] = c.current_objective.text
            d["contract_left"] = int(c.ends_at_unix_ms)

        if _hasf(a, "environment"):
            e = a.environment
            d["ext_temp"] = e.external_temperature
            d["radiation"] = e.ambient_radiation_rate
            d["breathable"] = bool(e.breathable_atmosphere)

    # ---------------- 炮塔 / 力反馈
    if _hasf(resp, "turret"):
        d["turret_amp"] = bool(resp.turret.light_amplification)

    if _hasf(resp, "force_feedback"):
        ff = resp.force_feedback
        d["gunfire"] = ff.gunfire
        d["shaker"] = ff.stick_shaker

    return d



def pack(d, seq, stale):
    flags = d["flags"] | (FLAG_STALE if stale else 0)

    def f(v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return 0.0
        return v if math.isfinite(v) else 0.0

    # 太空/无大气时 altitude 可能未设置或为 FLT_MAX，用 -1 告诉固件"显示 —"
    alt = f(d["alt"])
    if alt < 0 or alt >= 1_000_000:
        alt = -1.0

    body = struct.pack(
        FMT_BODY,
        MAGIC, VERSION, d["qt_state"] & 0xFF, flags,
        d["wpn_ready"] & 0xFF, d["wpn_total"] & 0xFF,
        f(d["speed"]), alt, f(d["radar_alt"]), f(d["heading"]),
        f(d["shield"]), f(d["hull"]), f(d["qt_spool"]), f(d["qt_calib"]),
        f(d["qt_eta"]), f(d["qt_dist"]), f(d["g"]), f(d["hr"]), f(d["boost"]),
        f(d["fps"]), f(d["ping"]), f(d["gunfire"]), f(d["shaker"]),
        seq & 0xFFFFFFFF,
    )
    return body + struct.pack("<H", crc16_ccitt(body))


# ---------------------------------------------------------------- 状态
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.at = 0.0
        self.count = 0

    def put(self, d):
        with self.lock:
            self.data = d
            self.at = time.monotonic()
            self.count += 1

    def get(self):
        with self.lock:
            return self.data, self.at


STATE = State()
MODE = "live"


# ------------------------------------------------------------------ 回传操作
# 官方 api.proto：
#   rpc ListTriggerableActions(ListTriggerableActionsRequest) returns (ListTriggerableActionsResponse)
#   rpc TriggerGameAction(TriggerGameActionRequest{action_name, hold_ms}) returns (TriggerGameActionResponse{status, message})
# 动作名是游戏引擎里的稳定 id，不能瞎猜，所以先 ListTriggerableActions 问一遍再用。
ACTION_STATUS = {
    0: "未指定", 1: "OK", 2: "未知动作", 3: "映射未激活", 4: "触发太频繁",
    5: "失败", 6: "该动作不支持长按", 7: "游戏当前屏蔽（过场/菜单/昏迷）",
}


def _md(passphrase):
    return (("authorization", "Bearer %s" % passphrase),)


def friendly(msg):
    """把 gRPC 的英文错误换成看得懂的中文"""
    m = str(msg or "")
    if "UNAVAILABLE" in m and ("Connection refused" in m or "all addresses" in m):
        return "连不上游戏：127.0.0.1:2942 没人监听 —— 游戏没开，或者没开遥测"
    if "UNAUTHENTICATED" in m:
        return "口令不对：去游戏 通讯(Comms) 设置里看口令，和电脑上填的要一模一样"
    if "RESOURCE_EXHAUSTED" in m:
        return "口令错太多次被限流了，等 1 秒再试"
    if "UNKNOWN_ACTION" in m or "未知" in m:
        return m + "（这艘船/当前状态没这个动作，用「重新拉动作清单」以游戏返回的为准）"
    return m


def list_actions(addr, passphrase, timeout=5.0):
    """问游戏要一份「现在能触发的动作」清单"""
    out = {"ok": False, "err": "", "actions": []}
    try:
        with grpc.insecure_channel(addr) as ch:
            stub = api_pb2_grpc.GameTelemetryServiceStub(ch)
            r = stub.ListTriggerableActions(api_pb2.ListTriggerableActionsRequest(),
                                            metadata=_md(passphrase), timeout=timeout)
            out["ok"] = True
            out["actions"] = [{"n": a.action_name, "c": a.category or "", "h": bool(a.holdable)}
                              for a in r.actions]
    except grpc.RpcError as e:
        out["err"] = friendly("%s: %s" % (e.code().name, (e.details() or "").strip()))
    except Exception as e:                       # noqa: BLE001
        out["err"] = friendly("%s: %s" % (type(e).__name__, e))
    return out


def trigger_action(addr, passphrase, name, hold_ms=0, timeout=5.0):
    """按一下某个游戏动作（收放起落架、开关舱门、分配电力……都走这里）"""
    out = {"ok": False, "status": -1, "msg": ""}
    try:
        req = api_pb2.TriggerGameActionRequest(action_name=str(name))
        if hold_ms:
            req.hold_ms = int(hold_ms)
        with grpc.insecure_channel(addr) as ch:
            stub = api_pb2_grpc.GameTelemetryServiceStub(ch)
            r = stub.TriggerGameAction(req, metadata=_md(passphrase), timeout=timeout)
            st = int(r.status)
            out["status"] = st
            out["ok"] = (st == 1)
            txt = (r.message or "").strip()
            base = ACTION_STATUS.get(st, "状态 %d" % st)
            out["msg"] = txt or base
            if st == 2:
                out["msg"] = "这艘船/当前状态没有这个动作（用「重新拉动作清单」以游戏返回的为准）"
            elif st == 3:
                out["msg"] = "游戏里这张动作表没激活：先坐进驾驶位"
            elif st == 4:
                out["msg"] = "按太快了，等一下再按"
            elif st == 6:
                out["msg"] = "这个动作不支持长按"
            elif st == 7:
                out["msg"] = "游戏现在屏蔽这个动作（过场/菜单/昏迷）"
    except grpc.RpcError as e:
        out["msg"] = friendly("%s: %s" % (e.code().name, (e.details() or "").strip()))
    except Exception as e:                       # noqa: BLE001
        out["msg"] = friendly("%s: %s" % (type(e).__name__, e))
    return out


def stream_worker(addr, passphrase, after_rejection):
    """一直重连地读流"""
    if after_rejection:
        time.sleep(1.0)
    metadata = (("authorization", f"Bearer {passphrase}"),)
    delay = 0.5
    while True:
        try:
            with grpc.insecure_channel(addr) as ch:
                stub = api_pb2_grpc.GameTelemetryServiceStub(ch)
                print(f"[grpc] connecting {addr} ...", flush=True)
                for resp in stub.TelemetryStream(api_pb2.TelemetryStreamRequest(), metadata=metadata):
                    STATE.put(extract(resp))
                    delay = 0.5
            print("[grpc] stream ended, reconnecting", flush=True)
        except grpc.RpcError as e:
            code = e.code()
            if code == grpc.StatusCode.UNAUTHENTICATED:
                print("[grpc] 口令错误或缺失 (UNAUTHENTICATED)。请在游戏内重新复制口令。", flush=True)
                os._exit(2)
            if code == grpc.StatusCode.UNAVAILABLE:
                det = (e.details() or "").replace("\r", " ").replace("\n", " ")
                hint = "游戏没运行" if "refused" in det.lower() else "遥测服务未就绪"
                print(f"[grpc] UNAVAILABLE ({hint})，2 秒后重试", flush=True)
            elif code == grpc.StatusCode.RESOURCE_EXHAUSTED:
                print("[grpc] 被限流 (RESOURCE_EXHAUSTED)：口令错误次数过多，等 1 秒再试", flush=True)
                delay = 1.0
            else:
                print(f"[grpc] {code}: {e.details()}", flush=True)
        except Exception as e:                       # noqa: BLE001
            print(f"[grpc] {type(e).__name__}: {e}", flush=True)
        time.sleep(delay)
        delay = min(delay * 2, 5.0)


def mock_worker():
    """无游戏也能测外设：造一组缓慢变化的假数据
    顺便把自动翻页会踩到的状态都演一遍：量子校准/跃迁、船体告急、ping 抖动。
    """
    t0 = time.monotonic()
    while True:
        t = time.monotonic() - t0
        shield = max(0.0, min(1.0, 0.6 + 0.4 * math.sin(t / 3)))
        ph = t % 30                              # 每 30 秒演一轮量子状态
        qt_state = 3 if ph < 8 else (4 if ph < 14 else 2)
        ping = 38 + 6 * math.sin(t / 2)
        if (t % 45) > 41:                        # 偶尔来一段延迟抖动，触发"系统"页
            ping += 95
        d.update(
            # 飞行仪表
            vspeed=8 * math.sin(t / 3), atmos=0.94,
            h_fuel=max(0.0, 0.72 - 0.0006 * (t % 600)), q_fuel=0.55, g_max=9.2,
            # 舰船
            ship_name="Aegis Sabre", ship_maker="Aegis Dynamics",
            ship_class="AEGS_Sabre", ship_type="飞船", shield_faces=6,
            lights=True, doors="关", doors_lock="未锁",
            mode="SCM", mode_spool=True,
            gear=("展开" if (t % 60) > 50 else "收起"),
            land=("落地" if (t % 60) > 52 else "飞行"),
            vtol="收起", transform="收起", boost_out=0.6 + 0.3 * math.sin(t / 20),
            boost_on=True, boost_crit=((t % 30) > 27),
            # 电源
            power_on=9, power_plant=True, engines=True, pwr_weapons=True, coolers=True,
            life_support=True, grav_gen=True, sensors=True, shield_gen=True, shield_emit=True,
            # 告示牌
            ann_pwr="正常", ann_wpn="正常", ann_thr="正常", ann_shld="正常",
            ann_cool="正常", ann_qdrv="正常", ann_radr="正常", ann_prox="正常",
            ann_hit=("次闪" if shield < 0.35 else "正常"), ann_misl="正常",
            ann_worst=("次闪" if shield < 0.35 else "正常"),
            # 飞行辅助
            ifcs_coupled="开", ifcs_esp="开", ifcs_gcomp="开", ifcs_gsafe="关",
            ifcs_cruise="无", ifcs_limit="关", ifcs_prox="无", ifcs_prox_land="无",
            ifcs_stab="开", ifcs_core="无", ifcs_command="开", ifcs_wind="开", gsafe_boost=False,
            hud_scm=False, hud_nav=True, hud_labels=True, course_pred=False,
            light_amp=False, turret_amp=False,
            # 量子
            qt_dest="耶拉 · 采矿站 12" if qt_state in (3, 4) else "未指定",
            # 武器
            wpn_power=4, wpn_name="Tarantula GT-870", wpn_preset="Laser Repeat",
            wpn_preset_no=1, cm_decoy=48, cm_noise=12, gimbal=True, lag_pip=False,
            # 生命 / 环境
            hp=0.86, oxygen=0.95, hunger=0.62, thirst=0.58, body_temp=36.6,
            pressure=101.3, gravity=1.0, intox=0,
            ext_temp=-42.5, radiation=0.02, breathable=True,
            # 角色 / 任务
            player="Nomad", locomotion="坐姿", crew="驾驶员", seat="Pilot",
            uec=248150, operator=("量子导航" if qt_state in (3, 4) else "飞行"),
            loc="十字军 · 耶拉", jurisdiction="UEE 领地", armistice=False, crime=0,
            contract="货物运输：耶拉", contract_obj="把 6 SCU 货送到轨道站",
            contract_done=1, contract_total=3, contract_giver="红风物流",
            contract_left=int(time.time() * 1000) + 900_000,
            # 游戏 / 性能
            game_state="游戏中", menu_open=False, game_mode="PU",
            shard="Perseus (US East)", shard_id="pub_use1_1234567",
            universe_time=int(time.time() * 1000), server_fps=29.5 + math.sin(t / 4),
            hitch=2, frame_ms=1000.0 / max(1.0, 58 + 4 * math.sin(t / 1.3)),
            main_ms=9.1, render_ms=12.3, gpu_ms=14.6,
            vram_used=8324, vram_budget=12288, loss=0.1,
            net_in=125000, net_out=42000,
        )

        STATE.put(d)
        time.sleep(0.05)


def serial_worker(port, baud, hz):
    import serial
    ser = serial.Serial()
    ser.port = port
    ser.baudrate = baud
    ser.timeout = 0
    # CH340/CP2102 开发板的自动复位电路会把板子拉进 bootloader。
    # 打开前先声明 DTR/RTS 无效，这样 open() 时就不会触发复位。
    try:
        ser.dtr = False
        ser.rts = False
    except Exception:      # noqa: BLE001  某些 pyserial 版本要求先 open
        pass
    try:
        ser.open()
    except Exception as e:  # noqa: BLE001
        print(f"[serial] 打不开 {port}: {e}\n  用 --list-ports 查串口号；被别的程序占用也会这样", flush=True)
        os._exit(1)
    try:
        ser.dtr = False
        ser.rts = False
    except Exception:      # noqa: BLE001
        pass
    print(f"[serial] {port} @ {baud} (每 {1/hz*1000:.0f} ms 一帧, {FRAME_LEN} 字节)", flush=True)
    seq = 0
    period = 1.0 / hz
    next_t = time.monotonic()
    last_print = 0.0
    while True:
        d, at = STATE.get()
        now = time.monotonic()
        stale = d is None or (now - at) > 2.0
        pkt = pack(d, seq, stale) if d else pack(
            dict(speed=0, alt=0, radar_alt=0, heading=0, shield=0, hull=0, qt_spool=0,
                 qt_calib=0, qt_eta=0, qt_dist=0, g=0, hr=0, boost=0, fps=0, ping=0,
                 gunfire=0, shaker=0, flags=0, qt_state=0, wpn_ready=0, wpn_total=0),
            seq, True)
        ser.write(pkt)
        seq += 1
        if now - last_print > 1.0:
            last_print = now
            if d and not stale:
                print(f"  spd {d['speed']*3.6:7.1f} km/h  alt {d['alt']:8.0f} m  "
                      f"shld {d['shield']*100:5.1f}%  hull {d['hull']*100:5.1f}%  "
                      f"qt {d['qt_state']} {d['qt_spool']*100:3.0f}%  "
                      f"hr {d['hr']:3.0f}  fps {d['fps']:3.0f}  ping {d['ping']:5.1f}  "
                      f"frames {STATE.count}", flush=True)
            else:
                print(f"  [无数据] 等游戏进入宇宙 (frames {STATE.count})", flush=True)
        next_t += period
        sleep = next_t - time.monotonic()
        if sleep > 0:
            time.sleep(sleep)
        else:
            next_t = time.monotonic()


def print_worker():
    last = 0.0
    while True:
        d, at = STATE.get()
        now = time.monotonic()
        if now - last >= 1.0:
            last = now
            if d and now - at < 2.0:
                print(f"  spd {d['speed']*3.6:7.1f} km/h  alt {d['alt']:8.0f} m  radar {d['radar_alt']:7.0f} m  "
                      f"hdg {d['heading']:5.0f}°  shld {d['shield']*100:5.1f}%  hull {d['hull']*100:5.1f}%  "
                      f"g {d['g']:4.1f}  boost {d['boost']*100:3.0f}%  qt {d['qt_state']} {d['qt_spool']*100:3.0f}% "
                      f"eta {d['qt_eta']:4.0f}s  hr {d['hr']:3.0f}  fps {d['fps']:3.0f}  ping {d['ping']:5.1f}  "
                      f"wpn {d['wpn_ready']}/{d['wpn_total']}  ff {d['gunfire']:.2f}/{d['shaker']:.2f}", flush=True)
            else:
                print("  [无数据] 游戏没运行 / 遥测未开 / 没进宇宙", flush=True)
        time.sleep(0.1)


def main():
    global MODE
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", default="127.0.0.1:2942")
    ap.add_argument("--passphrase", default=None)
    ap.add_argument("--passphrase-file", default="passphrase.txt")
    ap.add_argument("--serial", default=None, help="如 COM5；留空则不发串口")
    ap.add_argument("--baud", type=int, default=921600)
    ap.add_argument("--hz", type=float, default=20.0)
    ap.add_argument("--print", dest="do_print", action="store_true", help="控制台显示数值")
    ap.add_argument("--no-serial", action="store_true")
    ap.add_argument("--mock", action="store_true", help="不连游戏，发假数据测外设")
    ap.add_argument("--preview", nargs="?", const=8123, type=int, metavar="PORT",
                    help="开 OLED 模拟屏网页（默认 8123）")
    ap.add_argument("--list-ports", action="store_true")
    ap.add_argument("--no-open", action="store_true", help="--preview 时不自动打开浏览器")
    a = ap.parse_args()

    if a.list_ports:
        from serial.tools import list_ports
        for p in list_ports.comports():
            print(f"{p.device:10} {p.description}")
        return

    if a.mock:
        MODE = "mock"
        print("[mock] 假数据模式（不连游戏）", flush=True)
        threading.Thread(target=mock_worker, daemon=True).start()
    else:
        passphrase = a.passphrase
        if not passphrase:
            path = a.passphrase_file
            if os.path.exists(path):
                passphrase = open(path, encoding="utf-8").read().strip()
            else:
                print(f"缺少口令：把口令写进 {path}，或用 --passphrase（测外设可用 --mock）")
                return 1
        if not passphrase:
            print("口令为空")
            return 1
        threading.Thread(target=stream_worker, args=(a.addr, passphrase, False), daemon=True).start()

    if a.preview is not None:
        import preview
        preview.start(a.preview, STATE, lambda: MODE)
        url = f"http://127.0.0.1:{a.preview}/"
        print(f"[preview] OLED 模拟屏: {url}", flush=True)
        if not a.no_open:
            import webbrowser
            threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    if a.serial and not a.no_serial:
        # --print 和 --serial 可以同时用：打印只是额外开一个线程，
        # 不能像以前那样把串口发送挡掉（否则板子一直显示"无数据"）。
        if a.do_print:
            threading.Thread(target=print_worker, daemon=True).start()
        serial_worker(a.serial, a.baud, a.hz)
    else:
        print_worker()


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except KeyboardInterrupt:
        print("\n停止")
