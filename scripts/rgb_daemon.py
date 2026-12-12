"""
antigravity-mechrevo-rgb: Background RGB Daemon for MECHREVO / Tongfang Laptops (Windows)
Hardware supported (zero third-party dependencies, native Windows hid.dll / setupapi.dll):
  - ITE 8291 (048D:600B): 6x21 per-key RGB keyboard
      * Types state word sequentially: 1.0s/letter -> 5.0s all lit -> 1.0s rest -> repeat
      * Top row (Row 5, Esc..End, 20 keys): Live left-to-right progress bar for the
        soonest-firing timer of the currently focused Antigravity conversation
  - ITE 8233 (048D:7001): Chassis coast lightbar (Zone 2, 0x22 + save=1)
      * Hardware-animated status indicator (zero CPU overhead)
"""

import ctypes
import json
import math
import os
import sys
import time
from ctypes import wintypes

setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
hid = ctypes.WinDLL("hid", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

DIGCF_PRESENT = 0x02
DIGCF_DEVICEINTERFACE = 0x10
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x01
FILE_SHARE_WRITE = 0x02
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
ERROR_ALREADY_EXISTS = 183

STATE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "AntigravityMechrevoRGB")
STATE_FILE = os.path.join(STATE_DIR, "state.json")
PID_FILE = os.path.join(STATE_DIR, "daemon.pid")
MUTEX_NAME = "Local\\AntigravityMechrevoRGBDaemonMutex"


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.c_void_p),
    ]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("UsagePage", wintypes.USHORT),
        ("InputReportByteLength", wintypes.USHORT),
        ("OutputReportByteLength", wintypes.USHORT),
        ("FeatureReportByteLength", wintypes.USHORT),
        ("Reserved", wintypes.USHORT * 17),
        ("NumberLinkCollectionNodes", wintypes.USHORT),
        ("NumberInputButtonCaps", wintypes.USHORT),
        ("NumberInputValueCaps", wintypes.USHORT),
        ("NumberInputDataIndices", wintypes.USHORT),
        ("NumberOutputButtonCaps", wintypes.USHORT),
        ("NumberOutputValueCaps", wintypes.USHORT),
        ("NumberOutputDataIndices", wintypes.USHORT),
        ("NumberFeatureButtonCaps", wintypes.USHORT),
        ("NumberFeatureValueCaps", wintypes.USHORT),
        ("NumberFeatureDataIndices", wintypes.USHORT),
    ]


hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
hid.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
hid.HidD_GetPreparsedData.restype = wintypes.BOOLEAN
hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
hid.HidP_GetCaps.restype = wintypes.LONG
hid.HidD_SetFeature.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
hid.HidD_SetFeature.restype = wintypes.BOOLEAN

setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
setupapi.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID), wintypes.DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]

kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
kernel32.WriteFile.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE


# Calibrated MECHREVO YAOSHI (X6AR55xY) 6x21 per-key matrix map
KEYMAP = {
    "Q": (3, 3), "W": (3, 4), "E": (3, 5), "R": (3, 6), "T": (3, 7),
    "Y": (3, 8), "U": (3, 9), "I": (3, 10), "O": (3, 11), "P": (3, 12),
    "A": (2, 3), "S": (2, 4), "D": (2, 5), "F": (2, 6), "G": (2, 7),
    "H": (2, 8), "J": (2, 9), "K": (2, 10), "L": (2, 11),
    "Z": (1, 4), "X": (1, 5), "C": (1, 6), "V": (1, 7), "B": (1, 8),
    "N": (1, 9), "M": (1, 10),
}

# Top row progress bar: Row 5, cols 1..20 (all 20 keys from Esc to End)
BAR_ROW = 5
BAR_COLS = list(range(1, 21))

# Per-state scene definitions:
#   word: spelled on main keyboard (1.0s/letter -> 5.0s all lit -> 1.0s rest)
#   color: RGB tuple for lit letters
#   bar: (mode, r, g, b, brightness, speed) for coast lightbar (048D:7001)
SCENES = {
    "session_start": {
        "word": "GEMINI",
        "color": (0, 235, 255),
        "bar": (0x02, 145, 0, 255, 85, 2),
    },
    "thinking": {
        "word": "THINK",
        "color": (190, 40, 255),
        "bar": (0x04, 145, 0, 255, 100, 2),
    },
    "run": {
        "word": "RUN",
        "color": (0, 235, 255),
        "bar": (0x05, 0, 220, 255, 100, 2),
    },
    "command": {
        "word": "RUN",
        "color": (0, 235, 255),
        "bar": (0x05, 0, 220, 255, 100, 2),
    },
    "read": {
        "word": "READ",
        "color": (80, 195, 255),
        "bar": (0x02, 40, 140, 255, 90, 2),
    },
    "agent": {
        "word": "AGENT",
        "color": (255, 40, 210),
        "bar": (0x03, 220, 0, 200, 95, 2),
    },
    "coding": {
        "word": "CODE",
        "color": (0, 240, 120),
        "bar": (0x03, 0, 230, 130, 95, 2),
    },
    "search": {
        "word": "WEB",
        "color": (70, 120, 255),
        "bar": (0x06, 60, 0, 255, 100, 2),
    },
    "tool_other": {
        "word": "WORK",
        "color": (220, 40, 255),
        "bar": (0x03, 180, 0, 255, 95, 2),
    },
    "waiting_timer": {
        "word": "WAIT",
        "color": (255, 160, 0),
        "bar": (0x02, 145, 0, 255, 80, 3),
    },
    "done": {
        "word": "GEMINI",
        "color": (0, 235, 255),
        "bar": (0x02, 145, 0, 255, 85, 2),
    },
}

BG_COLOR = (5, 0, 15)


def open_ite(pid):
    guid = GUID()
    hid.HidD_GetHidGuid(ctypes.byref(guid))
    dev_info = setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if dev_info == INVALID_HANDLE_VALUE:
        return None
    try:
        idx = 0
        while True:
            iface_data = SP_DEVICE_INTERFACE_DATA()
            iface_data.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
            if not setupapi.SetupDiEnumDeviceInterfaces(dev_info, None, ctypes.byref(guid), idx, ctypes.byref(iface_data)):
                break
            idx += 1
            req_size = wintypes.DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(dev_info, ctypes.byref(iface_data), None, 0, ctypes.byref(req_size), None)
            if req_size.value == 0:
                continue
            buf = ctypes.create_string_buffer(req_size.value)
            cb_size = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            ctypes.memmove(buf, ctypes.byref(wintypes.DWORD(cb_size)), 4)
            if not setupapi.SetupDiGetDeviceInterfaceDetailW(dev_info, ctypes.byref(iface_data), buf, req_size.value, None, None):
                continue
            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            if f"vid_048d&pid_{pid:04x}" not in path.lower():
                continue
            h = kernel32.CreateFileW(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, 0, None)
            if h == INVALID_HANDLE_VALUE:
                continue
            ppd = ctypes.c_void_p()
            ok = False
            if hid.HidD_GetPreparsedData(h, ctypes.byref(ppd)):
                caps = HIDP_CAPS()
                if hid.HidP_GetCaps(ppd, ctypes.byref(caps)) == 0x00110000:
                    if caps.UsagePage == 0xFF03 and caps.FeatureReportByteLength == 9:
                        ok = True
                hid.HidD_FreePreparsedData(ppd)
            if ok:
                return h
            kernel32.CloseHandle(h)
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(dev_info)
    return None


def send_feature(h, data8):
    buf = (ctypes.c_ubyte * 9)(0x00, *[b & 0xFF for b in data8])
    return bool(hid.HidD_SetFeature(h, buf, 9))


def write_output(h, data64):
    buf = (ctypes.c_ubyte * 65)(0x00, *[b & 0xFF for b in data64])
    written = wintypes.DWORD(0)
    return bool(kernel32.WriteFile(h, buf, 65, ctypes.byref(written), None))


def kb_enter_perkey(h, brightness=46):
    return send_feature(h, [0x08, 0x02, 0x33, 0x00, max(0, min(50, brightness)), 0x00, 0x00, 0x00])


def kb_write_matrix(h, grid):
    for row in range(6):
        b_plane = [grid[row][c][2] for c in range(21)]
        g_plane = [grid[row][c][1] for c in range(21)]
        r_plane = [grid[row][c][0] for c in range(21)]
        if not send_feature(h, [0x16, 0x00, row, 0x00, 0x00, 0x00, 0x00, 0x00]):
            return False
        if not write_output(h, b_plane + g_plane + r_plane + [0x00]):
            return False
    return True


def bar_set(h, mode, r, g, b, brightness=85, speed=2):
    if not send_feature(h, [0x14, 0x00, 0x01, r, g, b, 0x00, 0x01]):
        return False
    return send_feature(h, [0x08, 0x22, mode, speed, max(0, min(100, brightness)), 0x01, 0x00, 0x01])


def lerp_rgb(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"focusedConversationId": "default", "conversations": {}}


def get_antigravity_window_title():
    """Return the top-most visible Antigravity window title via Win32 user32/kernel32."""
    found = []

    def enum_cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not hproc:
            return True
        try:
            exe_buf = ctypes.create_unicode_buffer(260)
            size = wintypes.DWORD(260)
            if kernel32.QueryFullProcessImageNameW(hproc, 0, exe_buf, ctypes.byref(size)):
                if os.path.basename(exe_buf.value).lower() == "antigravity.exe":
                    title_buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, title_buf, length + 1)
                    title = title_buf.value.strip()
                    if title:
                        found.append(title)
                        return False
        finally:
            kernel32.CloseHandle(hproc)
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    except Exception:
        pass
    return found[0] if found else ""


def _norm_title(t):
    t = (t or "").strip().lower()
    if t.endswith("..."):
        t = t[:-3].rstrip()
    elif t.endswith("…"):
        t = t[:-1].rstrip()
    return t


def get_focused_conv(state, active_win_title):
    """
    Strictly follow the conversation currently selected in the Antigravity window:
      1. Match `active_win_title` against recorded `windowTitle` of known conversations
         (handles truncated titles ending in '...').
      2. If `active_win_title` clearly belongs to a different/new conversation -> show default GEMINI.
      3. Otherwise follow `focusedConversationId`.
    """
    convs = state.get("conversations")
    if not isinstance(convs, dict) or not convs:
        return "default", {"scene": state.get("scene", "done"), "timers": state.get("timers", [])}

    if active_win_title:
        tl = _norm_title(active_win_title)
        best_match = None
        for cid, cdata in convs.items():
            wtl = _norm_title(cdata.get("windowTitle"))
            if not wtl or not tl:
                continue
            if tl == wtl or tl.startswith(wtl) or wtl.startswith(tl):
                if best_match is None or float(cdata.get("updated_at", 0)) > float(best_match[1].get("updated_at", 0)):
                    best_match = (cid, cdata)
        if best_match is not None:
            return best_match

        fid = state.get("focusedConversationId")
        if fid and fid in convs:
            fwt = _norm_title(convs[fid].get("windowTitle"))
            if tl in ("antigravity", "new conversation") or (fwt and not (tl == fwt or tl.startswith(fwt) or fwt.startswith(tl))):
                return f"window:{active_win_title}", {"scene": "done", "timers": []}

    fid = state.get("focusedConversationId")
    if fid and fid in convs:
        return fid, convs[fid]
    latest_id = max(convs.keys(), key=lambda k: float(convs[k].get("updated_at", 0)))
    return latest_id, convs[latest_id]


def draw_word_cycle(grid, word, color, elapsed):
    """
    Typing loop:
      - 1.0s per letter individually (previous turns off as next lights up)
      - 1.0s all off
      - 5.0s all letters lit together
      - 1.0s all off -> repeat
    """
    chars = [ch for ch in word.upper() if ch in KEYMAP]
    if not chars:
        return
    n = len(chars)
    per_letter = 1.0
    type_dur = n * per_letter
    gap1_dur = 1.0
    hold_dur = 5.0
    gap2_dur = 1.0
    cycle_len = type_dur + gap1_dur + hold_dur + gap2_dur
    t = elapsed % cycle_len

    if t < type_dur:
        # Individual letter phase: only current letter is lit for 3.0s
        idx = int(t // per_letter)
        sub_t = t - idx * per_letter
        cur_r, cur_c = KEYMAP[chars[idx]]
        if sub_t < 0.22:
            grid[cur_r][cur_c] = lerp_rgb(color, (255, 255, 255), 0.65)
        else:
            grid[cur_r][cur_c] = color
    elif t < type_dur + gap1_dur:
        # 1.0s pause after finishing all letters
        return
    elif t < type_dur + gap1_dur + hold_dur:
        # 5.0s all letters lit together
        for ch in chars:
            r, c = KEYMAP[ch]
            grid[r][c] = color
    else:
        # 1.0s rest before next cycle
        return


def draw_timer_bar(grid, timer, now):
    """
    Left-to-right 20-key progress bar on Row 5 (Esc..End, cols 1..20)
    for the soonest-firing active timer of the focused conversation.
    """
    duration = max(0.5, float(timer.get("duration", 1.0)))
    fire_at = float(timer.get("fire_at", now))
    remaining = max(0.0, fire_at - now)
    progress = max(0.0, min(1.0, 1.0 - (remaining / duration)))

    total_keys = len(BAR_COLS)
    exact_fill = progress * total_keys
    full_keys = int(exact_fill)
    frac = exact_fill - full_keys

    track_bg = (14, 0, 32)
    for c in BAR_COLS:
        grid[BAR_ROW][c] = track_bg

    for i, c in enumerate(BAR_COLS):
        pos_t = i / max(1, total_keys - 1)
        if pos_t < 0.55:
            bar_col = lerp_rgb((0, 235, 255), (165, 0, 255), pos_t / 0.55)
        else:
            bar_col = lerp_rgb((165, 0, 255), (255, 145, 0), (pos_t - 0.55) / 0.45)

        if i < full_keys:
            grid[BAR_ROW][c] = bar_col
        elif i == full_keys and full_keys < total_keys:
            pulse = 0.75 + 0.25 * math.sin(now * 8.0)
            intensity = max(0.18, frac) * pulse
            grid[BAR_ROW][c] = lerp_rgb(track_bg, bar_col, intensity)


def main():
    os.makedirs(STATE_DIR, exist_ok=True)

    mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return

    with open(PID_FILE, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))

    kb = open_ite(0x600B)
    bar = open_ite(0x7001)
    if kb:
        kb_enter_perkey(kb, 46)

    last_display_key = None
    last_bar_cfg = None
    scene_start_time = time.monotonic()
    last_perkey_assert = 0.0
    last_title_poll = 0.0
    active_win_title = ""
    last_flash_fire_at = 0.0
    flash_until = 0.0

    try:
        while True:
            now_wall = time.time()
            now_mono = time.monotonic()
            state = load_state()

            if state.get("stop_daemon"):
                break

            # Poll active Antigravity window title every 0.25s so sidebar clicks switch lighting live!
            if (now_mono - last_title_poll) >= 0.25:
                active_win_title = get_antigravity_window_title()
                last_title_poll = now_mono

            conv_id, conv = get_focused_conv(state, active_win_title)
            raw_timers = conv.get("timers", [])
            active_timers = [t for t in raw_timers if float(t.get("fire_at", 0)) > now_wall]
            soonest_timer = min(active_timers, key=lambda t: float(t["fire_at"])) if active_timers else None

            for t in raw_timers:
                fa = float(t.get("fire_at", 0))
                if last_flash_fire_at < fa <= now_wall and (now_wall - fa) < 1.0:
                    last_flash_fire_at = fa
                    flash_until = now_mono + 0.6

            raw_scene = conv.get("scene", "done")
            effective_scene = "waiting_timer" if (raw_scene == "done" and soonest_timer is not None) else raw_scene
            cfg = SCENES.get(effective_scene, SCENES["done"])

            display_key = (conv_id, effective_scene)
            if display_key != last_display_key:
                last_display_key = display_key
                scene_start_time = now_mono
                last_perkey_assert = 0.0  # Re-assert per-key mode on scene switch

            bar_cfg = cfg["bar"]
            if bar_cfg != last_bar_cfg:
                if bar is None:
                    bar = open_ite(0x7001)
                if bar is not None:
                    if bar_set(bar, *bar_cfg):
                        last_bar_cfg = bar_cfg
                    else:
                        kernel32.CloseHandle(bar)
                        bar = None

            grid = [[BG_COLOR for _ in range(21)] for _ in range(6)]
            draw_word_cycle(grid, cfg["word"], cfg["color"], now_mono - scene_start_time)

            if now_mono < flash_until:
                flash_c = (255, 255, 255) if int((flash_until - now_mono) * 12) % 2 == 0 else (0, 240, 255)
                for c in BAR_COLS:
                    grid[BAR_ROW][c] = flash_c
            elif soonest_timer is not None:
                draw_timer_bar(grid, soonest_timer, now_wall)

            if kb is None:
                kb = open_ite(0x600B)
                last_perkey_assert = 0.0
            if kb is not None:
                # Re-assert 0x33 per-key mode every 0.5s so OEM app / keyboard wake never flashes static red
                if (now_mono - last_perkey_assert) >= 0.5:
                    if kb_enter_perkey(kb, 46):
                        last_perkey_assert = now_mono
                    else:
                        kernel32.CloseHandle(kb)
                        kb = None
            if kb is not None:
                if not kb_write_matrix(kb, grid):
                    kernel32.CloseHandle(kb)
                    kb = None

            time.sleep(0.08)
    finally:
        if kb:
            kernel32.CloseHandle(kb)
        if bar:
            kernel32.CloseHandle(bar)
        if mutex:
            kernel32.CloseHandle(mutex)


def run_foreground_test(duration=12.0):
    """Clean foreground preview of WAIT typing + 20-key top-row timer bar."""
    kb = open_ite(0x600B)
    bar = open_ite(0x7001)
    if not kb:
        print("ERROR: Could not open ITE 8291 keyboard (048D:600B).", flush=True)
        return
    kb_enter_perkey(kb, 48)
    if bar:
        bar_set(bar, 0x02, 145, 0, 255, brightness=85, speed=2)

    start_wall = time.time()
    fire_at = start_wall + duration
    timer = {"start": start_wall, "fire_at": fire_at, "duration": duration}
    start_mono = time.monotonic()

    try:
        while True:
            now_wall = time.time()
            now_mono = time.monotonic()
            if now_wall >= fire_at:
                break
            grid = [[BG_COLOR for _ in range(21)] for _ in range(6)]
            draw_word_cycle(grid, "WAIT", (255, 160, 0), now_mono - start_mono)
            draw_timer_bar(grid, timer, now_wall)
            if not kb_write_matrix(kb, grid):
                break
            time.sleep(0.08)

        for i in range(6):
            grid = [[BG_COLOR for _ in range(21)] for _ in range(6)]
            fc = (255, 255, 255) if i % 2 == 0 else (0, 240, 255)
            for c in BAR_COLS:
                grid[BAR_ROW][c] = fc
            draw_word_cycle(grid, "GEMINI", (0, 235, 255), 8.0)
            kb_write_matrix(kb, grid)
            time.sleep(0.12)

        grid = [[BG_COLOR for _ in range(21)] for _ in range(6)]
        draw_word_cycle(grid, "GEMINI", (0, 235, 255), 8.0)
        kb_write_matrix(kb, grid)
    finally:
        if kb:
            kernel32.CloseHandle(kb)
        if bar:
            kernel32.CloseHandle(bar)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--test":
        dur = float(sys.argv[2]) if len(sys.argv) > 2 else 12.0
        run_foreground_test(dur)
    else:
        main()
