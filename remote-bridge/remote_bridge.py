"""G9N9N / Chromecast 遥控器按键桥接 —— 让 0x011B 批次在 Windows 上全键可用。

背景
----
0x011B 固件发出的 HID 报告是 3 字节（报告ID 0x02 + 2 字节 consumer usage），
但描述符声明的是 3 字节 payload，Windows HID 解析器按长度校验失败后整包丢弃，
所以 Raw Input / 按键映射工具都收不到。本程序在 WUDFHost.exe（HOGP 用户态驱动
宿主）里挂钩 NtDeviceIoControlFile，在 HID 解析器之前读到报告原文。

映射来源
--------
唯一配置源是 Remote Buddy 自己的配置文件：

    %APPDATA%\\RemoteBuddy\\config.json  ->  Devices[i].Mappings[]

也就是说，在 Remote Buddy 界面里改按键映射，这里会自动热重载并立即按新规则
执行单击 / 双击 / 长按，手势时序与 Remote Buddy 的 RemoteButtonGestures 一致。

用法:
  python remote_bridge.py                 # 常驻运行
  python remote_bridge.py --learn         # 只打印 usage 码，不执行动作
  python remote_bridge.py --dump          # 打印当前读到的映射表后退出
  python remote_bridge.py --test Up       # 手动执行一次某个按键的动作
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as W
import datetime
import json
import os
import re
import sys
import threading
import time

import frida


class _NullStream:
    """pythonw 下没有控制台，sys.stdout 为 None，print 会抛异常。"""

    def write(self, *_a, **_k):
        return 0

    def flush(self):
        pass


if sys.stdout is None:
    sys.stdout = _NullStream()
if sys.stderr is None:
    sys.stderr = _NullStream()

MODULE = "microsoft.bluetooth.profiles.hidovergatt.dll"
IOCTL_REPORT = 0x80018483        # WUDF 传输 HOGP 报告消息
_GOOD_PID = None                 # 上次成功附加的宿主 PID，用于加速重连
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_LOG = os.path.join(HERE, "bridge.log")
DEVICE_PROFILES = os.path.join(HERE, "device_profiles.json")

APPDATA = os.environ.get("APPDATA") or os.path.expanduser(r"~\AppData\Roaming")
RB_CONFIG = os.path.join(APPDATA, "RemoteBuddy", "config.json")

# 遥控器物理按键 -> Remote Buddy 的 Button 名
BUTTON_OF_USAGE = {
    0x0042: "Up",
    0x0043: "Down",
    0x0044: "Left",
    0x0045: "Right",
    0x0041: "Ok",
    0x0224: "Back",
    0x0223: "Home",
    0x00E9: "VolumeUp",
    0x00EA: "VolumeDown",
    0x00E2: "Mute",
    0x00CD: "PlayPause",
    0x0189: "Input",       # 输入源切换键（协议表：0x0189 / 0x0089 均为 Input）
    0x0089: "Input",
    0x019E: "Power",
    0x0077: "YouTube",     # 谷歌私有 usage，非标准 Consumer 页含义
    0x0078: "Netflix",
    0x0079: "Custom",
    0x0221: "Menu",
}
USAGE_OF_BUTTON = {v: k for k, v in BUTTON_OF_USAGE.items()}
# 一个逻辑按键可能对应多个 usage（如 Input = 0x0189 / 0x0089），全部注册才能各批次都生效
USAGES_OF_BUTTON = {}
for _usage, _button in BUTTON_OF_USAGE.items():
    USAGES_OF_BUTTON.setdefault(_button, []).append(_usage)

# 手势时序（毫秒）—— 与 Remote Buddy 的 RemoteButtonGestures 完全一致
DOUBLE_MS = 300         # DoubleClickMilliseconds
LONG_MS = 550           # LongPressMilliseconds
REPEAT_START_MS = 350   # RepeatStartMilliseconds
REPEAT_MS = 100         # RepeatIntervalMilliseconds
MAX_REPEAT_S = 60.0     # MaximumRepeatMilliseconds

# ---------------------------------------------------------------- 进程枚举
# 用 Toolhelp 而不是 frida.enumerate_processes()：后者在计划任务等受限环境下
# 会返回空列表，导致找不到 WUDFHost。

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
ULONG_PTR_P = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

_k32.CreateToolhelp32Snapshot.argtypes = [W.DWORD, W.DWORD]
_k32.CreateToolhelp32Snapshot.restype = W.HANDLE
_k32.Process32FirstW.argtypes = [W.HANDLE, ctypes.c_void_p]
_k32.Process32FirstW.restype = W.BOOL
_k32.Process32NextW.argtypes = [W.HANDLE, ctypes.c_void_p]
_k32.Process32NextW.restype = W.BOOL
_k32.CloseHandle.argtypes = [W.HANDLE]
_k32.CloseHandle.restype = W.BOOL

TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE = ctypes.c_void_p(-1).value


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", W.DWORD),
        ("cntUsage", W.DWORD),
        ("th32ProcessID", W.DWORD),
        ("th32DefaultHeapID", ULONG_PTR_P),
        ("th32ModuleID", W.DWORD),
        ("cntThreads", W.DWORD),
        ("th32ParentProcessID", W.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", W.DWORD),
        ("szExeFile", W.WCHAR * 260),
    ]


def find_pids(exe_name: str):
    """按可执行文件名枚举 PID（含其它会话里的进程）。"""
    pids = []
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE or not snap:
        return pids
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        target = exe_name.lower()
        while ok:
            if entry.szExeFile.lower() == target:
                pids.append(entry.th32ProcessID)
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return pids


def enable_debug_privilege():
    """附加 WUDFHost（SYSTEM 进程）需要 SeDebugPrivilege。

    从登录项 / 计划任务启动的进程默认不启用该权限，必须在进程内显式打开，
    否则 Frida 会报 PermissionDeniedError('unable to access process with pid ...')。
    """
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    TOKEN_ADJUST_PRIVILEGES = 0x0020
    TOKEN_QUERY = 0x0008
    SE_PRIVILEGE_ENABLED = 0x0002

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", W.DWORD), ("HighPart", ctypes.c_long)]

    class LUID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", LUID), ("Attributes", W.DWORD)]

    class TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [("PrivilegeCount", W.DWORD),
                    ("Privileges", LUID_AND_ATTRIBUTES * 1)]

    try:
        kernel.GetCurrentProcess.argtypes = []
        kernel.GetCurrentProcess.restype = W.HANDLE
        kernel.CloseHandle.argtypes = [W.HANDLE]
        kernel.CloseHandle.restype = W.BOOL
        advapi.OpenProcessToken.argtypes = [W.HANDLE, W.DWORD, ctypes.POINTER(W.HANDLE)]
        advapi.OpenProcessToken.restype = W.BOOL
        advapi.LookupPrivilegeValueW.argtypes = [W.LPCWSTR, W.LPCWSTR,
                                                 ctypes.POINTER(LUID)]
        advapi.LookupPrivilegeValueW.restype = W.BOOL
        advapi.AdjustTokenPrivileges.argtypes = [W.HANDLE, W.BOOL,
                                                 ctypes.POINTER(TOKEN_PRIVILEGES),
                                                 W.DWORD, ctypes.c_void_p,
                                                 ctypes.c_void_p]
        advapi.AdjustTokenPrivileges.restype = W.BOOL

        token = W.HANDLE()
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(),
                                       TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
                                       ctypes.byref(token)):
            return False, f"OpenProcessToken 失败 err={ctypes.get_last_error()}"
        try:
            luid = LUID()
            if not advapi.LookupPrivilegeValueW(None, "SeDebugPrivilege", ctypes.byref(luid)):
                return False, f"LookupPrivilegeValue 失败 err={ctypes.get_last_error()}"
            tp = TOKEN_PRIVILEGES()
            tp.PrivilegeCount = 1
            tp.Privileges[0].Luid = luid
            tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
            if not advapi.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0, None, None):
                return False, f"AdjustTokenPrivileges 失败 err={ctypes.get_last_error()}"
            if ctypes.get_last_error() == 1300:       # ERROR_NOT_ALL_ASSIGNED
                return False, "令牌里没有 SeDebugPrivilege"
            return True, "已启用 SeDebugPrivilege"
        finally:
            kernel.CloseHandle(token)
    except Exception as exc:  # noqa: BLE001
        return False, repr(exc)

# ---------------------------------------------------------------- 按键注入

ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD),
                ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", W.WORD), ("wScan", W.WORD), ("dwFlags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", W.DWORD), ("wParamL", W.WORD), ("wParamH", W.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", W.DWORD), ("u", _INPUTUNION)]


KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
INPUT_KEYBOARD = 1

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.SendInput.argtypes = [W.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
_user32.SendInput.restype = W.UINT

VK = {
    "win": 0x5B, "lwin": 0x5B, "rwin": 0x5C, "apps": 0x5D, "menu": 0x5D,
    "esc": 0x1B, "escape": 0x1B, "enter": 0x0D, "return": 0x0D,
    "tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "home": 0x24, "end": 0x23, "pgup": 0x21, "pgdn": 0x22,
    "pagedown": 0x22, "pageup": 0x21,
    "insert": 0x2D, "capslock": 0x14, "printscreen": 0x2C, "prtsc": 0x2C,
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12,
    "vol_up": 0xAF, "volumeup": 0xAF, "vol_down": 0xAE, "volumedown": 0xAE,
    "mute": 0xAD, "play_pause": 0xB3, "playpause": 0xB3,
    "next": 0xB0, "nexttrack": 0xB0, "prev": 0xB1, "previoustrack": 0xB1,
    "stop": 0xB2, "media": 0xB5, "mail": 0xB4, "browser": 0xAC, "search": 0xAA,
    "sleep": 0x5F,
    "semicolon": 0xBA, "comma": 0xBC, "period": 0xBE, "slash": 0xBF,
    "backslash": 0xDC, "minus": 0xBD, "plus": 0xBB, "equals": 0xBB,
    "lbracket": 0xDB, "rbracket": 0xDD, "quote": 0xDE, "grave": 0xC0,
}
for _i in range(1, 25):
    VK[f"f{_i}"] = 0x6F + _i
for _c in "abcdefghijklmnopqrstuvwxyz":
    VK[_c] = ord(_c.upper())
for _d in "0123456789":
    VK[_d] = ord(_d)

MEDIA_OF_NAME = {
    "volumeup": 0xAF, "volumedown": 0xAE, "mute": 0xAD,
    "playpause": 0xB3, "play": 0xB3, "pause": 0xB3,
    "next": 0xB0, "nexttrack": 0xB0, "previous": 0xB1, "previoustrack": 0xB1,
    "stop": 0xB2,
}


def parse_combo(text):
    """把 "Ctrl+Shift+S" / "Win+Tab" / "Escape" 解析成 VK 列表。"""
    if not text:
        return None
    parts = [p.strip().lower() for p in str(text).split("+") if p.strip()]
    codes = []
    for p in parts:
        if p not in VK:
            return None
        codes.append(VK[p])
    return codes or None


def send_vk(codes, up=False):
    """按顺序发送按键；up=True 时按反序松开。"""
    seq = list(reversed(codes)) if up else list(codes)
    n = len(seq)
    arr = (INPUT * n)()
    for i, vk in enumerate(seq):
        arr[i].type = INPUT_KEYBOARD
        arr[i].ki.wVk = vk
        arr[i].ki.wScan = 0
        arr[i].ki.dwFlags = KEYEVENTF_KEYUP if up else 0
        arr[i].ki.time = 0
        arr[i].ki.dwExtraInfo = 0
    return _user32.SendInput(n, arr, ctypes.sizeof(INPUT)) == n


def tap_vk(codes):
    ok = send_vk(codes)
    time.sleep(0.012)
    send_vk(codes, up=True)
    return ok


def send_text(text):
    if not text:
        return False
    units = []
    for ch in text:
        o = ord(ch)
        if o > 0xFFFF:                       # 补充平面转代理对
            o -= 0x10000
            units.append(0xD800 + (o >> 10))
            units.append(0xDC00 + (o & 0x3FF))
        else:
            units.append(o)
    arr = (INPUT * (len(units) * 2))()
    for i, u in enumerate(units):
        for k in (0, 1):
            idx = i * 2 + k
            arr[idx].type = INPUT_KEYBOARD
            arr[idx].ki.wVk = 0
            arr[idx].ki.wScan = u
            arr[idx].ki.dwFlags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if k else 0)
            arr[idx].ki.time = 0
            arr[idx].ki.dwExtraInfo = 0
    return _user32.SendInput(len(arr), arr, ctypes.sizeof(INPUT)) == len(arr)


# ---------------------------------------------------------------- 动作解析

NONE = ("none",)


def build_action(kind, shortcut, text, media):
    """把 Remote Buddy 的一条动作字段翻译成可执行描述。"""
    kind = (kind or "").strip()
    if not kind or kind.lower() == "none":
        return NONE
    if kind == "KeyboardShortcut":
        codes = parse_combo(shortcut)
        if codes:
            return ("keys", codes)
        if shortcut:
            return ("bad", f"快捷键 '{shortcut}' 无法识别")
        return NONE
    if kind == "MediaControl":
        vk = MEDIA_OF_NAME.get((media or "").strip().lower())
        if vk:
            return ("keys", [vk])
        return ("bad", f"媒体键 '{media}' 无法识别")
    if kind in ("Text", "TextSnippet"):
        if text:
            return ("text", text)
        return NONE
    if kind == "ContinuousRepeat":
        return ("repeat_marker",)
    return ("bad", f"未知动作类型 '{kind}'")


def _fmt(a):
    if a is None:
        return "-"
    if a[0] == "none":
        return "无"
    if a[0] == "keys":
        return "键 " + "+".join(f"0x{v:02X}" for v in a[1])
    if a[0] == "text":
        return f"文本 '{a[1]}'"
    if a[0] == "repeat_marker":
        return "重复"
    return str(a[1])


class Rule:
    """一个 Button 的单击 / 双击 / 长按三条动作，对应 Remote Buddy 的 ButtonMapping。"""

    __slots__ = ("button", "click", "double", "long")

    def __init__(self, button):
        self.button = button
        self.click = NONE
        self.double = NONE
        self.long = NONE

    @property
    def has_double(self):
        # 与 RemoteButtonGestures.HasDoubleClick 同义
        return self.double[0] not in ("none", "repeat_marker")

    @property
    def has_long(self):
        # 长按被配成"具体动作"（不是 None、也不是 ContinuousRepeat）
        return self.long[0] not in ("none", "repeat_marker")

    @property
    def repeats(self):
        # 长按配成 ContinuousRepeat，且单击有动作
        return self.long[0] == "repeat_marker" and self.click[0] != "none"

    def describe(self):
        long_desc = "持续重复" if self.long[0] == "repeat_marker" else _fmt(self.long)
        return (f"{self.button}: 单击={_fmt(self.click)}"
                f"  双击={_fmt(self.double)}  长按={long_desc}")


def load_remote_buddy_rules(path=RB_CONFIG, emit=print):
    """从 Remote Buddy 的 config.json 读出当前设备的映射表。

    优先用 SelectedDeviceId 指向的设备，找不到就退回到第一台 G9N9N。
    返回 {usage: Rule}。读不到返回 None。
    """
    if not os.path.exists(path):
        emit(f"!! 找不到 Remote Buddy 配置 {path}")
        return None
    data = None
    for _ in range(6):                      # Remote Buddy 可能正在写盘，重试几次
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            break
        except (json.JSONDecodeError, OSError):
            time.sleep(0.12)
    if data is None:
        emit("!! 读取 Remote Buddy 配置失败（文件被占用或格式错误）")
        return None

    devices = data.get("Devices") or []
    selected = data.get("SelectedDeviceId")
    device = None
    for d in devices:
        if selected and d.get("Id") == selected:
            device = d
            break
    if device is None:
        for d in devices:
            if (d.get("ModelType") or "").startswith("GoogleG9N9N"):
                device = d
                break
    if device is None and devices:
        device = devices[0]
    if device is None:
        emit("!! 配置里没有任何设备记录")
        return None

    rules = {}
    for m in device.get("Mappings") or []:
        button = (m.get("Button") or "").strip()
        usages = USAGES_OF_BUTTON.get(button)
        if not usages:
            continue                        # Menu / LiveTv / YouTube 等本机没有物理键
        r = Rule(button)
        r.click = build_action(m.get("ClickAction"), m.get("ClickShortcut"),
                               m.get("ClickText"), m.get("ClickMedia"))
        r.double = build_action(m.get("DoubleClickAction"), m.get("DoubleClickShortcut"),
                                m.get("DoubleClickText"), m.get("DoubleClickMedia"))
        r.long = build_action(m.get("LongPressAction"), m.get("LongPressShortcut"),
                              m.get("LongPressText"), m.get("LongPressMedia"))
        for usage in usages:
            rules[usage] = r

    emit(f"# 映射来源 {path}")
    emit(f"# 设备 {device.get('Name')} ({device.get('Id')})  共 {len(rules)} 个按键")
    return rules


# ---------------------------------------------------------------- 手势状态机

class _Press:
    """一次物理按下。字段与 RemoteButtonGestures.Press 对应。"""

    __slots__ = ("rule", "is_down", "is_second", "fired",
                 "long_at", "repeat_next", "repeat_start", "click_at")

    def __init__(self, rule):
        self.rule = rule
        self.is_down = True
        self.is_second = False
        self.fired = False
        self.long_at = None
        self.repeat_next = None
        self.repeat_start = None
        self.click_at = None


class Player:
    """把 按下 / 松开 翻译成 单击 / 双击 / 长按，行为对齐 Remote Buddy。"""

    def __init__(self, emit):
        self.emit = emit
        self.rules = {}
        self.lock = threading.RLock()
        self.presses = {}
        self._stop = None

    def set_rules(self, rules):
        with self.lock:
            self.rules = rules

    # ---- 执行
    def execute(self, action, label=""):
        if action is None:
            return
        kind = action[0]
        if kind == "none":
            return
        if kind == "keys":
            if tap_vk(action[1]):
                self.emit(f"  {label} 执行")
            else:
                self.emit(f"  !! {label} 注入失败 err={ctypes.get_last_error()}")
        elif kind == "text":
            if send_text(action[1]):
                self.emit(f"  {label} 输入文本")
        elif kind == "bad":
            self.emit(f"  !! {label} {action[1]}")

    # ---- 按下
    def on_press(self, usage):
        now = time.monotonic()
        with self.lock:
            rule = self.rules.get(usage)
            if rule is None:
                self.emit(f"  0x{usage:04X} 未在 Remote Buddy 里配置，已忽略")
                return

            press = self.presses.get(usage)
            if press is not None:
                if press.is_down:           # 同一键重复按下，忽略
                    return
                self._clear_timers(press)
                press.is_down = True
                press.is_second = True
            else:
                press = _Press(rule)
                self.presses[usage] = press
                if not press.rule.has_double and not press.rule.has_long:
                    press.fired = True
                    self.emit(f"  {rule.button} 单击")
                    self.execute(rule.click, rule.button)

            if press.rule.repeats:
                press.repeat_start = now
                press.repeat_next = now + REPEAT_START_MS / 1000.0
            elif press.rule.has_long:
                press.long_at = now + LONG_MS / 1000.0

    # ---- 松开
    def on_release(self, usage):
        now = time.monotonic()
        with self.lock:
            press = self.presses.get(usage)
            if press is None or not press.is_down:
                return
            press.is_down = False
            self._clear_timers(press)

            if not press.fired and not press.is_second and press.rule.has_double:
                # 等 300ms 看有没有第二次按下
                press.click_at = now + DOUBLE_MS / 1000.0
                return

            self.presses.pop(usage, None)
            if not press.fired:
                action = press.rule.double if press.is_second else press.rule.click
                self.emit(f"  {press.rule.button} {'双击' if press.is_second else '单击'}")
                self.execute(action, press.rule.button)

    @staticmethod
    def _clear_timers(press):
        press.long_at = None
        press.repeat_next = None
        press.click_at = None

    def release_all(self):
        """收到 0x00 松开报文时，把所有还处于按下状态的键一起收尾。"""
        with self.lock:
            for usage in list(self.presses):
                self.on_release(usage)

    # ---- 定时推进
    def tick(self):
        now = time.monotonic()
        with self.lock:
            for usage, press in list(self.presses.items()):
                rule = press.rule

                if press.click_at is not None and now >= press.click_at:
                    self.presses.pop(usage, None)
                    self.emit(f"  {rule.button} 单击")
                    self.execute(rule.click, rule.button)
                    continue

                if press.long_at is not None and now >= press.long_at:
                    press.long_at = None
                    press.fired = True
                    self.emit(f"  {rule.button} 长按")
                    self.execute(rule.long, rule.button)

                if press.repeat_next is not None and now >= press.repeat_next:
                    if now - press.repeat_start > MAX_REPEAT_S:
                        press.repeat_next = None
                        continue
                    press.fired = True
                    self.emit(f"  {rule.button} 重复")
                    self.execute(rule.click, rule.button)
                    press.repeat_next = now + REPEAT_MS / 1000.0

    def start(self, stop_event):
        self._stop = stop_event

        def loop():
            while not stop_event.wait(0.015):
                try:
                    self.tick()
                except Exception as exc:      # noqa: BLE001
                    self.emit(f"!! 手势循环异常: {exc}")
        t = threading.Thread(target=loop, name="gestures", daemon=True)
        t.start()
        return t


# ---------------------------------------------------------------- Frida 脚本

JS = r"""
'use strict';

const MODULE_HINT = 'microsoft.bluetooth.profiles.hidovergatt.dll';
let mod = null;
try { mod = Process.getModuleByName(MODULE_HINT); } catch (e) { mod = null; }

if (mod === null) {
  send({kind: 'no_module'});
} else {
  send({kind: 'module', base: mod.base.toString()});
  const ntdll = Process.getModuleByName('ntdll.dll');
  const target = ntdll.getExportByName('NtDeviceIoControlFile');
  send({kind: 'hooked'});

  Interceptor.attach(target, {
    onEnter(args) {
      const code = args[5].toInt32() >>> 0;
      if (code !== 0x80018483) return;
      const outBuf = args[8];
      const outLen = args[9].toInt32();
      if (outLen < 3 || outBuf.isNull()) return;
      let b;
      try { b = new Uint8Array(outBuf.readByteArray(outLen)); } catch (e) { return; }
      // 报告格式: [报告ID=0x02][usage 低字节][usage 高字节]
      if (b[0] !== 0x02) return;
      const usage = b[1] | (b[2] << 8);
      send({kind: 'usage', usage: usage, t: Date.now()});
    },
  });
  send({kind: 'ready'});
}
"""


# ---------------------------------------------------------------- 设备版本
# 011B 和 0110 是两支固件不同的谷歌遥控器：
#   011B —— 固件报告比描述符短一个字节，HID 解析器整包丢弃，所有键都得靠桥接补；
#   0110 —— 大部分键能被系统正常解析，只有少数键需要桥接兜底。
# 同一支遥控器同一时间只应连接一支，否则按键会串到同一套映射里。

_REMOTE_ENUM = r"SYSTEM\CurrentControlSet\Enum\BTHLEDEVICE"


def detect_remote_revisions():
    """读注册表里已配对的谷歌遥控器：{蓝牙地址: REV}。

    子键名形如
      {00001812-...}_Dev_VID&0218d1_PID&9450_REV&011b_b585d046eee6
    """
    found = {}
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _REMOTE_ENUM) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                try:
                    name = winreg.EnumKey(key, i)
                except OSError:
                    continue
                m = re.search(r"REV&([0-9A-F]{4})_([0-9A-F]{12})", name, re.I)
                if m:
                    found[m.group(2).upper()] = m.group(1).upper()
    except OSError:
        pass
    return found


def load_device_profiles():
    """读 device_profiles.json；缺文件时用默认值。"""
    try:
        with open(DEVICE_PROFILES, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {"active": "auto", "profiles": {}}


# ---------------------------------------------------------------- 桥接主体

class Bridge:
    def __init__(self, log_path=DEFAULT_LOG, stop_event=None, sink=None,
                 learn=False, config=RB_CONFIG):
        self.learn = learn
        self.config_path = config
        self.stop_event = stop_event or threading.Event()
        self.sink = sink
        self.device = frida.get_local_device()
        self.lock = threading.Lock()
        self.log = None if sink else open(log_path, "a", encoding="utf-8", buffering=1)
        self.player = Player(self.emit)
        self.rules = {}
        self.config_stamp = None
        self.session = None
        self.script = None
        self.last_find_error = ""
        self._last_note = 0.0
        self.rev = None                 # 当前遥控器固件版本，011B / 0110
        self.skip_usages = set()        # 这些键由 Remote Buddy 原生处理，桥接不重复注入

    def emit(self, text):
        if self.sink is not None:
            self.sink(text)
            return
        line = f"{datetime.datetime.now():%H:%M:%S} {text}"
        try:
            print(line, flush=True)
        except Exception:  # noqa: BLE001
            pass
        with self.lock:
            try:
                self.log.write(line + "\n")
            except Exception:  # noqa: BLE001
                pass

    # ---- 热重载 Remote Buddy 配置
    def reload_if_changed(self, force=False):
        try:
            stamp = os.path.getmtime(self.config_path)
        except OSError:
            if force:
                self.emit(f"!! 找不到 {self.config_path}")
            return
        if not force and stamp == self.config_stamp:
            return
        rules = load_remote_buddy_rules(self.config_path, self.emit)
        if rules is not None:
            changed = self.config_stamp is not None
            self.config_stamp = stamp
            self.rules = rules
            self.player.set_rules(rules)
            if changed:
                self.emit("# 映射已在 Remote Buddy 里更新，已生效")
            if force:
                for u in sorted(rules):
                    self.emit("  " + rules[u].describe())

    def watch_config(self):
        def loop():
            while not self.stop_event.wait(1.0):
                try:
                    self.reload_if_changed()
                except Exception as exc:      # noqa: BLE001
                    self.emit(f"!! 配置重载失败: {exc}")
        threading.Thread(target=loop, name="config-watch", daemon=True).start()

    # ---- Frida 回调
    def _on_message(self, message, data):
        if message["type"] == "error":
            self.emit(f"!! JS 错误 {message.get('description')}")
            return
        p = message.get("payload") or {}
        kind = p.get("kind")
        if kind == "no_module":
            self.emit("# 宿主未加载 HOGP 模块，等待重连")
        elif kind == "ready":
            self.emit("# 桥接就绪，等待按键")
        elif kind == "hooked":
            self.emit("# 已挂钩 HOGP 报告通道")
        elif kind == "usage":
            self.handle_usage(p["usage"])

    def handle_usage(self, usage):
        if usage == 0:
            self.player.release_all()
            return
        if self.learn:
            self.emit(f"  0x{usage:04X}  raw")
            return
        if usage in self.skip_usages:
            self.emit(f"  0x{usage:04X} 原生已处理，桥接跳过")
            return
        self.player.on_press(usage)

    # ---- 设备版本与按键过滤

    def refresh_device_profile(self):
        """按 device_profiles.json 决定当前是哪支遥控器、哪些键交给系统原生处理。"""
        cfg = load_device_profiles()
        active = str(cfg.get("active") or "auto").strip().upper()
        found = detect_remote_revisions()          # {地址: REV}
        if active in ("011B", "0110"):
            self.rev = active
        elif "011B" in found.values():
            # 两支都在时优先按 011B 处理：它的键全靠桥接，缺了会完全不能用
            self.rev = "011B"
        else:
            self.rev = next(iter(found.values()), None)

        profile = (cfg.get("profiles") or {}).get(self.rev) or {}
        skip = set()
        for item in profile.get("skip") or []:
            try:
                skip.add(int(str(item), 16) if isinstance(item, str) else int(item))
            except (TypeError, ValueError):
                pass
        self.skip_usages = skip

        names = "、".join(f"{addr}/{rev}" for addr, rev in found.items()) or "无"
        self.emit(f"# 遥控器 {self.rev or '未识别'}（已配对：{names}），原生已处理键 {len(skip)} 个")
        if len(found) > 1:
            self.emit("# 提示：检测到多支遥控器同时配对。请只连接当前要用的一支，"
                      "否则另一支的按键也会套用同一套映射。")

    # ---- 宿主发现
    def find_host(self):
        global _GOOD_PID
        errors = []
        pids = find_pids("WUDFHost.exe")
        if not pids:
            self.last_find_error = "没有 WUDFHost 进程"
            return None
        # 上次成功的宿主优先试，重开 Remote Buddy 时能少等一两秒
        if _GOOD_PID in pids:
            pids.remove(_GOOD_PID)
            pids.insert(0, _GOOD_PID)
        for pid in pids:
            t = None
            try:
                t = self.device.attach(pid)
                probe = t.create_script(
                    "try { Process.getModuleByName('%s'); send(true); }"
                    " catch (e) { send(false); }" % MODULE)
                box = {}
                probe.on("message", lambda m, d: box.update({"ok": m.get("payload")}))
                probe.load()
                time.sleep(0.25)
                probe.unload()
                if box.get("ok"):
                    _GOOD_PID = pid
                    return pid
                errors.append(f"{pid}: 未加载 HOGP 模块")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{pid}: {exc!r}")
            finally:
                try:
                    t and t.detach()
                except Exception:  # noqa: BLE001
                    pass
        self.last_find_error = "; ".join(errors)
        return None

    def attach(self, pid):
        self.session = self.device.attach(pid)
        self.script = self.session.create_script(JS)
        self.script.on("message", self._on_message)
        self.script.load()
        self.emit(f"# 已附加 WUDFHost pid={pid}")

    def start(self):
        ok, msg = enable_debug_privilege()
        self.emit(f"# 调试权限: {msg}")
        if not ok:
            self.emit("# !! 附加系统进程可能被拒绝，建议以管理员身份运行")
        self.refresh_device_profile()
        self.reload_if_changed(force=True)
        self.watch_config()
        self.player.start(self.stop_event)
        self._thread = threading.Thread(target=self.run, name="frida", daemon=True)
        self._thread.start()

    def stop(self, timeout=8):
        """停止并回收：断开 Frida、卸载脚本、结束所有辅助线程。"""
        self.stop_event.set()
        t = getattr(self, "_thread", None)
        if t is not None and t.is_alive():
            t.join(timeout)

    def run(self):
        self.emit("# G9N9N 按键桥接启动" + ("（学习模式，只打印码）" if self.learn else ""))
        try:
            while not self.stop_event.is_set():
                pid = self.find_host()
                if pid is None:
                    now = time.monotonic()
                    if now - self._last_note >= 30:
                        self.emit(f"# 等待遥控器宿主…（{self.last_find_error}）")
                        self._last_note = now
                    if self.stop_event.wait(3):
                        break
                    continue
                self._last_note = 0.0
                try:
                    self.attach(pid)
                    while not self.stop_event.wait(2):
                        if self.session is not None and self.session.is_detached:
                            break
                    if not self.stop_event.is_set():
                        self.emit("# 宿主连接断开")
                except Exception as exc:  # noqa: BLE001
                    self.emit(f"# 附加中断: {exc}")
                finally:
                    try:
                        self.script and self.script.unload()
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        self.session and self.session.detach()
                    except Exception:  # noqa: BLE001
                        pass
                    self.script = self.session = None
                if not self.stop_event.is_set():
                    self.stop_event.wait(2)
        except KeyboardInterrupt:
            self.emit("# 用户停止")
        finally:
            self.emit("# 按键桥接已停止")
            if self.log:
                try:
                    self.log.close()
                except Exception:  # noqa: BLE001
                    pass


def main():
    args = sys.argv[1:]
    learn = "--learn" in args
    config = RB_CONFIG
    if "--config" in args:
        config = args[args.index("--config") + 1]

    if "--dump" in args:
        found = detect_remote_revisions()
        if found:
            print("# 检测到已配对的谷歌遥控器：" +
                  "、".join(f"REV&{rev}（地址 …{addr[-6:]}）" for addr, rev in found.items()))
        else:
            print("# 未在注册表中找到已配对的谷歌遥控器（请先在 Windows 蓝牙设置中配对）")
        rules = load_remote_buddy_rules(config, print)
        if rules is None:
            return 1
        for u in sorted(rules):
            print(f"0x{u:04X}  {rules[u].describe()}")
        return 0

    if "--test" in args:
        name = args[args.index("--test") + 1]
        rules = load_remote_buddy_rules(config, print)
        if not rules:
            return 1
        target = None
        if name.lower().startswith("0x"):
            target = int(name, 16)
        else:
            target = USAGE_OF_BUTTON.get(name)
            if target is None:
                for u, r in rules.items():
                    if r.button.lower() == name.lower():
                        target = u
                        break
        rule = rules.get(target)
        if rule is None:
            print(f"没有 {name} 的映射")
            return 1
        print("执行:", rule.describe())
        Player(print).execute(rule.click, rule.button)
        return 0

    bridge = Bridge(learn=learn, config=config)
    bridge.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        bridge.stop_event.set()
    return 0


if __name__ == "__main__":
    sys.exit(main())
