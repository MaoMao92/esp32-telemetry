#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线自检：studio 生成的文本帧能不能被固件的 applyRemote 正确解析。

firmware_apply_remote() 是 esp32_oled.ino 里 applyRemote() 的等价实现：
  - 帧 = 'P' '|' 标题 '|' 大字 '|' 单位 '|' 行1 '|' 行2 '\n'
  - 按 '|' 拆出 5 段（不含开头的 P）
  - 每段拷进定长缓冲：title[26] big[16] unit[10] l1[52] l2[52]（UTF-8 字节，含结尾 0）
  - 整行 ≤ 200 字节
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "gen"))

import studio  # noqa: E402

LIMITS = {"title": 25, "big": 15, "unit": 9, "l1": 51, "l2": 51}
ORDER = ("title", "big", "unit", "l1", "l2")


def firmware_apply_remote(line):
    """返回 (ok, dict|err)"""
    if not line.endswith("\n"):
        return False, "缺结尾换行"
    body = line[:-1]
    if not body.startswith("P|"):
        return False, "缺 P| 前缀"
    parts = body[2:].split("|")
    if len(parts) != 5:
        return False, "字段数 %d != 5" % len(parts)
    out = {}
    for k, v in zip(ORDER, parts):
        raw = v.encode("utf-8")
        if len(raw) > LIMITS[k]:
            return False, "%s 超长 %d>%d 字节" % (k, len(raw), LIMITS[k])
        out[k] = v
    if len(line.encode("utf-8")) > 200:
        return False, "整行超长"
    return True, out


def build_line(page, d, stale):
    """与 studio.serial_worker 里一模一样的组帧逻辑"""
    txt = studio.render_page(page, d, stale)
    return "P|" + "|".join(studio._clean(txt[k], studio.FIELD_BYTES[k]) for k in ORDER) + "\n"


def main():
    import json
    d = dict(speed=183.0, alt=14805.0, radar_alt=345.0, heading=286.0, shield=0.96, hull=0.24,
             qt_spool=0.42, qt_calib=0.5, qt_eta=12.0, qt_dist=880000.0, g=1.1, hr=77.0,
             boost=0.62, fps=58.0, ping=38.0, gunfire=0.0, shaker=0.0, flags=1 | 4 | 16,
             qt_state=0, wpn_ready=3, wpn_total=4, seq=1)
    cases = []
    for page in studio.DEFAULT_CONFIG["pages"]:
        cases.append(("默认页 " + page["name"], page, d, False))
    # 极端值：超长中文、含 | 和换行、字段名写错
    cases.append(("超长+非法字符", {
        "name": "脏数据", "title": "这是一个特别特别特别长的标题", "big": "123456789",
        "unit": "公里每小时", "l1": "含竖线|和\n换行 还超长 还超长 还超长 还超长",
        "l2": "错字段{nosuch} {speed}"}, d, False))
    # 无数据（stale）
    cases.append(("无数据", studio.DEFAULT_CONFIG["pages"][0], None, True))

    bad = 0
    for name, page, data, stale in cases:
        line = build_line(page, data, stale)
        ok, res = firmware_apply_remote(line)
        n = len(line.encode("utf-8"))
        print(("[PASS] " if ok else "[FAIL] ") + "%-14s %3dB  %s" % (name, n, line.replace("\n", "\\n")))
        if ok:
            print("        解析: " + json.dumps(res, ensure_ascii=False))
        else:
            print("        " + res)
            bad += 1
    print("\n%d/%d 通过" % (len(cases) - bad, len(cases)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
