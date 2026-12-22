# -*- coding: utf-8 -*-
"""按键模拟：网页上按按钮 -> 电脑这边把键敲进游戏窗口

星际公民的遥测接口是只读的，想「用按钮收放起落架/配电」只能走键盘模拟：
先把游戏窗口切到前台，再按配置好的键（SendInput + 扫描码，DirectInput 的游戏也认）。

按钮里写什么：
    "n"            单个键
    "shift+n"      组合键（shift / ctrl / alt 都行）
    "f5"           功能键、数字、字母、空格(space)、回车(enter)、esc、tab
    "mouse1"       鼠标左键（mouse2=右键, mouse3=中键）
"""

import ctypes
import time
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

INPUT_KEYBOARD = 1
INPUT_MOUSE = 0
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
MAPVK_VK_TO_VSC = 0

MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x0020, 0x0040


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.POINTER(wt.ULONG))]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.POINTER(wt.ULONG))]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _U)]


NAMES = {
    "space": 0x20, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B,
    "tab": 0x09, "backspace": 0x08, "shift": 0x10, "ctrl": 0x11, "alt": 0x12,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "home": 0x24, "end": 0x23, "pgup": 0x21, "pgdn": 0x22, "insert": 0x2D,
    "delete": 0x2E, "del": 0x2E, "-": 0xBD, "=": 0xBB, ",": 0xBC, ".": 0xBE,
    "/": 0xBF, ";": 0xBA, "'": 0xDE, "[": 0xDB, "]": 0xDD, "\\": 0xDC, "`": 0xC0,
}


def _vk(tok):
    """一个键名 -> 虚拟键码"""
    t = tok.strip().lower()
    if not t:
        return None
    if t in NAMES:
        return NAMES[t]
    if len(t) == 1:
        ch = t.upper()
        if "A" <= ch <= "Z" or "0" <= ch <= "9":
            return ord(ch)
    if t.startswith("f") and t[1:].isdigit():
        n = int(t[1:])
        if 1 <= n <= 24:
            return 0x70 + n - 1
    return None


def parse(spec):
    """'shift+n' -> ([0x10], 0x4E)；认不出来就返回 (None, None)"""
    s = str(spec or "").strip()
    if not s:
        return None, None
    if s.lower().startswith("mouse"):
        return [], s.lower()
    parts = [p for p in s.replace("+", " ").split() if p]
    if not parts:
        return None, None
    *mods, key = parts
    mv = []
    for m in mods:
        v = _vk(m)
        if v not in (0x10, 0x11, 0x12, 0x5B, 0x5C):      # 只接受 shift/ctrl/alt/win
            return None, None
        mv.append(v)
    kv = _vk(key)
    if kv is None:
        return None, None
    return mv, kv


def _send(inp):
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def _key(vk, up=False):
    sc = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = KEYBDINPUT(wVk=0, wScan=sc, dwFlags=KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0),
                          time=0, dwExtraInfo=None)
    _send(inp)


def _mouse(btn, up=False):
    flags = {1: (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
             2: (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
             3: (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP)}.get(btn)
    if not flags:
        return False
    inp = INPUT(type=INPUT_MOUSE)
    inp.u.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=flags[1 if up else 0],
                          time=0, dwExtraInfo=None)
    _send(inp)
    return True


# ---------------------------------------------------------------- 找游戏窗口
PROC_NAMES = ("starcitizen.exe", "starcitizen launcher.exe", "rsi launcher.exe")
TITLE_HINTS = ("star citizen", "星际公民")


def _proc_name(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)      # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.split("\\")[-1].lower()
    finally:
        kernel32.CloseHandle(h)
    return ""


def find_game():
    """返回 (hwnd, 标题)；找不到就 (0, '')"""
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _lp):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value
        low = title.lower()
        hit = any(t in low for t in TITLE_HINTS)
        if not hit:
            p = _proc_name(hwnd)
            hit = p in PROC_NAMES
        if hit and "launcher" not in low:
            found.append((hwnd, title))
            return False
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else (0, "")


def focus_game():
    """把游戏窗口切到前台，返回 (ok, 标题)"""
    hwnd, title = find_game()
    if not hwnd:
        return False, ""
    if user32.GetForegroundWindow() == hwnd:
        return True, title
    # SetForegroundWindow 有前台锁，借用当前前台线程的输入队列绕过去
    fg = user32.GetForegroundWindow()
    tid_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    tid_me = kernel32.GetCurrentThreadId()
    attached = False
    if tid_fg and tid_fg != tid_me:
        attached = bool(user32.AttachThreadInput(tid_me, tid_fg, True))
    try:
        user32.ShowWindow(hwnd, 9)          # SW_RESTORE
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(tid_me, tid_fg, False)
    time.sleep(0.06)
    return user32.GetForegroundWindow() == hwnd, title


def tap(spec, hold=70, need_focus=True):
    """按一下配置里那个键。返回 (ok, 说明)"""
    mods, key = parse(spec)
    if mods is None:
        return False, "按键写法不认识：%s" % spec
    if need_focus:
        ok, title = focus_game()
        if not ok:
            return False, "没找到游戏窗口（游戏开着吗？窗口别最小化）"
    hold = max(20, min(1000, int(hold or 70))) / 1000.0
    if isinstance(key, str) and key.startswith("mouse"):
        if not _mouse(int(key[-1])):
            return False, "鼠标键不认识"
        time.sleep(hold)
        _mouse(int(key[-1]), True)
        return True, "已发 %s" % key
    for m in mods:
        _key(m)
    _key(key)
    time.sleep(hold)
    _key(key, True)
    for m in reversed(mods):
        _key(m, True)
    return True, "已发 %s" % spec


if __name__ == "__main__":
    import sys
    print("游戏窗口:", find_game())
    if len(sys.argv) > 1:
        print(tap(sys.argv[1]))
