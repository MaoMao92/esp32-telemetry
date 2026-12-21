"""离线校验：proto -> extract -> 82 字节包 -> 固件同款解析
不依赖游戏，验证两端偏移表/CRC 完全一致。
运行: .venv\\Scripts\\python.exe test_wire.py
"""
import math
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "gen"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bridge
from sc.game.telemetry.v1 import api_pb2, types_pb2


def build_sample():
    r = api_pb2.TelemetryStreamResponse()
    r.header.sequence = 1234
    r.game.state = types_pb2.GAME_STATE_IN_GAME
    r.game.debug.fps = 58.5
    r.game.debug.network.ping_ms = 42.5

    v = r.vehicle.state
    v.name = "Drake Cutlass Black"
    v.health = 0.82
    v.shields.level = 0.66
    v.master_mode.mode = types_pb2.VEHICLE_MASTER_MODE_SCM
    v.flight.instruments.speed = 100.0          # m/s -> 360 km/h
    v.flight.instruments.altitude = 12345.0
    v.flight.instruments.radar_altitude = 210.5
    v.flight.instruments.heading = 275.0
    v.flight.instruments.boost.reserves = 0.35
    v.flight.instruments.g_meter.current = 3.2
    v.flight.state.is_landed = False
    v.flight.state.gear = types_pb2.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED
    q = v.quantum_travel
    q.state = types_pb2.QUANTUM_TRAVEL_STATE_ALIGNING
    q.spool_ratio = 0.61
    q.calibration_ratio = 0.24
    q.eta_seconds = 73.0
    q.remaining_distance_m = 1_450_000.0

    for ready in (True, True, False):
        w = r.weapons.weapons.add()
        w.name = "CF-227"
        w.ready_to_fire = ready

    r.actor.vitals.heart_rate = 88.0
    r.force_feedback.gunfire = 0.4
    r.force_feedback.stick_shaker = 0.12
    return r


# ---- 固件同款解析（.ino 的偏移表照抄） ----
def firmware_parse(pkt: bytes) -> dict:
    assert len(pkt) == 82, len(pkt)
    assert pkt[0:2] == b"SC", pkt[0:2]
    assert pkt[2] == 1
    want = struct.unpack_from("<H", pkt, 80)[0]
    assert bridge.crc16_ccitt(pkt[:80]) == want, "CRC 不符"
    f = lambda o: struct.unpack_from("<f", pkt, o)[0]  # noqa: E731
    return dict(
        qt_state=pkt[3],
        flags=struct.unpack_from("<H", pkt, 4)[0],
        wpn_ready=pkt[6], wpn_total=pkt[7],
        speed=f(8), alt=f(12), radar_alt=f(16), heading=f(20),
        shield=f(24), hull=f(28), qt_spool=f(32), qt_calib=f(36),
        qt_eta=f(40), qt_dist=f(44), g=f(48), hr=f(52), boost=f(56),
        fps=f(60), ping=f(64), gunfire=f(68), shaker=f(72),
        seq=struct.unpack_from("<I", pkt, 76)[0],
    )


def main():
    resp = build_sample()
    d = bridge.extract(resp)
    pkt = bridge.pack(d, seq=7, stale=False)
    out = firmware_parse(pkt)

    checks = {
        "speed": (out["speed"], 100.0),
        "alt": (out["alt"], 12345.0),
        "radar_alt": (out["radar_alt"], 210.5),
        "heading": (out["heading"], 275.0),
        "shield": (out["shield"], 0.66),
        "hull": (out["hull"], 0.82),
        "qt_spool": (out["qt_spool"], 0.61),
        "qt_calib": (out["qt_calib"], 0.24),
        "qt_eta": (out["qt_eta"], 73.0),
        "qt_dist": (out["qt_dist"], 1_450_000.0),
        "g": (out["g"], 3.2),
        "hr": (out["hr"], 88.0),
        "boost": (out["boost"], 0.35),
        "fps": (out["fps"], 58.5),
        "ping": (out["ping"], 42.5),
        "gunfire": (out["gunfire"], 0.4),
        "shaker": (out["shaker"], 0.12),
    }
    bad = [(k, a, b) for k, (a, b) in checks.items() if not math.isclose(a, b, rel_tol=1e-5)]
    print(f"包长 {len(pkt)} 字节, CRC=0x{struct.unpack_from('<H', pkt, 80)[0]:04X}")
    print(f"标量字段 {len(checks)} 项: {'全部一致' if not bad else bad}")
    print(f"wpn {out['wpn_ready']}/{out['wpn_total']} (应为 2/3)   seq {out['seq']} (应为 7)   qt_state {out['qt_state']} (应为 3)")
    print(f"flags 0x{out['flags']:04X}:",
          "IN_VEHICLE" if out["flags"] & 1 else "-",
          "GEAR_OUT" if out["flags"] & 4 else "-",
          "SHIELDS" if out["flags"] & 16 else "-",
          "SCM" if out["flags"] & 512 else "-",
          "WEAPONS" if out["flags"] & 2048 else "-",
          "QT_PRESENT" if out["flags"] & 4096 else "-")

    # 太空高度应发 -1
    resp2 = api_pb2.TelemetryStreamResponse()
    resp2.vehicle.state.flight.instruments.altitude = 3.4028235e38
    d2 = bridge.extract(resp2)
    p2 = firmware_parse(bridge.pack(d2, 0, False))
    print("太空高度 ->", p2["alt"], "(应为 -1.0)")

    # 全零 + stale
    p3 = bridge.pack(bridge.extract(api_pb2.TelemetryStreamResponse()), 0, True)
    print("空帧 stale 位:", bool(firmware_parse(p3)["flags"] & 0x8000))

    ok = not bad and math.isclose(p2["alt"], -1.0)
    print("\n结果:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
