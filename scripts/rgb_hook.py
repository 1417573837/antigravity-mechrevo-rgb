"""
antigravity-mechrevo-rgb: Antigravity Lifecycle Hook Entrypoint
- Per-conversation state & timer isolation keyed by `conversationId`
- Automatically focuses the conversation the user just interacted with
  (SessionStart or new `lastUserInput`), so background conversations/subagents
  never steal keyboard lighting from the currently selected conversation.
- Runs in <20ms and outputs strict protojson on stdout.
"""

import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.request
from ctypes import wintypes

STATE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "AntigravityMechrevoRGB")
STATE_FILE = os.path.join(STATE_DIR, "state.json")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DAEMON_SCRIPT = os.path.join(SCRIPT_DIR, "rgb_daemon.py")
MUTEX_NAME = "Local\\AntigravityMechrevoRGBDaemonMutex"


def sync_conversation_titles(convs):
    """Best-effort sync of all conversation titles via official ConversationService/ListConversations."""
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS")
    token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
    if not addr or not token:
        return
    try:
        url = f"http://{addr}/product.v1.ConversationService/ListConversations"
        req = urllib.request.Request(
            url,
            data=b'{"pageSize": 50, "includeArchived": false}',
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": token,
            },
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=0.6) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        for item in data.get("conversations", []):
            cid = item.get("id") or item.get("conversationId")
            title = (
                (item.get("annotations") or {}).get("title")
                or item.get("title")
                or (item.get("metadata") or {}).get("title")
                or ""
            ).strip()
            if cid and title and cid in convs:
                convs[cid]["windowTitle"] = title
    except Exception:
        pass


def get_antigravity_window_title():
    """Return the top-most visible Antigravity window title via Win32 user32/kernel32."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    found = []

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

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
                        return False  # Top-most Antigravity window found
        finally:
            kernel32.CloseHandle(hproc)
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    except Exception:
        pass
    return found[0] if found else ""


def is_daemon_running():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    SYNCHRONIZE = 0x00100000
    h = kernel32.OpenMutexW(SYNCHRONIZE, False, MUTEX_NAME)
    if h:
        kernel32.CloseHandle(h)
        return True
    return False


def ensure_daemon():
    if is_daemon_running():
        return
    if not os.path.exists(DAEMON_SCRIPT):
        return
    py = sys.executable
    pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else py
    flags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    try:
        subprocess.Popen(
            [exe, DAEMON_SCRIPT],
            creationflags=flags,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("conversations"), dict):
                return data
    except Exception:
        pass
    return {"focusedConversationId": None, "conversations": {}, "stop_daemon": False}


def save_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_FILE)


def read_stdin_json():
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
        if raw:
            return json.loads(raw)
    except Exception:
        pass
    return {}


def main():
    args = sys.argv[1:]
    is_hook = False
    if "--hook" in args:
        is_hook = True
        args = [a for a in args if a != "--hook"]

    cmd = args[0] if args else "done"
    payload = read_stdin_json() if is_hook else {}
    hook_event = payload.get("hookEventName", "")
    now = time.time()

    state = load_state()
    state["stop_daemon"] = False

    if cmd == "stop_daemon":
        state["stop_daemon"] = True
        save_state(state)
        return

    if cmd == "sync_titles":
        convs = state.setdefault("conversations", {})
        sync_conversation_titles(convs)
        save_state(state)
        return

    convs = state.setdefault("conversations", {})
    # Prune stale conversations older than 24h (except focused)
    fid = state.get("focusedConversationId")
    for k in list(convs.keys()):
        if k != fid and (now - float(convs[k].get("updated_at", 0))) > 86400:
            del convs[k]

    conv_id = payload.get("conversationId") or fid or "default"
    user_input = payload.get("lastUserInput") or ""
    conv = convs.get(conv_id, {"scene": "done", "timers": [], "lastUserInput": "", "updated_at": 0.0})

    # Prune expired timers for this conversation
    timers = [t for t in conv.get("timers", []) if float(t.get("fire_at", 0)) > now - 5.0]

    # Decide whether this event represents user focus on this conversation:
    # - Manual CLI invocation always focuses
    # - SessionStart always focuses
    # - New user input (lastUserInput changed) focuses
    # - No focused conversation yet -> focuses
    prev_input = conv.get("lastUserInput", "")
    should_focus = (
        (not is_hook)
        or (not fid)
        or (fid not in convs)
        or (cmd == "session_start")
        or (bool(user_input) and user_input != prev_input)
    )
    win_title = get_antigravity_window_title()
    valid_title = bool(win_title and win_title.lower() not in ("antigravity", "new conversation"))

    if should_focus:
        state["focusedConversationId"] = conv_id
        if valid_title:
            conv["windowTitle"] = win_title
    elif not conv.get("windowTitle") and valid_title:
        # Auto-bind if this active conversation has no title yet and the current window title isn't claimed by another conv
        claimed = {
            (c.get("windowTitle") or "").strip().lower()
            for cid, c in convs.items()
            if cid != conv_id and c.get("windowTitle")
        }
        if win_title.lower() not in claimed:
            conv["windowTitle"] = win_title

    # Also backfill titles via ConversationService if env vars happen to be present
    if any(not c.get("windowTitle") for c in convs.values()):
        sync_conversation_titles(convs)

    if user_input:
        conv["lastUserInput"] = user_input

    if cmd == "test_timer":
        dur = float(args[1]) if len(args) > 1 else 15.0
        timers.append({"start": now, "fire_at": now + dur, "duration": dur})
        conv["scene"] = "done"
    elif cmd == "tool":
        tc = payload.get("toolCall", {}) or {}
        tname = (tc.get("name") or "").lower()
        targs = tc.get("args") or {}

        if tname == "schedule":
            dur = targs.get("DurationSeconds") or targs.get("durationSeconds")
            if dur is not None:
                try:
                    dur_f = float(dur)
                    if dur_f > 0:
                        timers.append({"start": now, "fire_at": now + dur_f, "duration": dur_f})
                except (ValueError, TypeError):
                    pass
            conv["scene"] = "waiting_timer"
        elif tname in ("run_command", "run_workflow"):
            conv["scene"] = "run"
        elif tname == "call_mcp_tool":
            mcp_tool = str(targs.get("ToolName") or targs.get("toolName") or "").lower()
            if any(k in mcp_tool for k in ("run_", "exec", "install_")):
                conv["scene"] = "run"
            elif any(k in mcp_tool for k in ("read_", "get_", "list_", "inspect_")):
                conv["scene"] = "read"
            else:
                conv["scene"] = "tool_other"
        elif tname in ("read_file", "read_resource", "list_resources"):
            conv["scene"] = "read"
        elif tname in ("invoke_subagent", "send_message", "manage_subagents", "define_subagent", "swarm"):
            conv["scene"] = "agent"
        elif tname in ("edit_file", "write_file"):
            conv["scene"] = "coding"
        elif tname == "search_web" or tname.startswith("browser"):
            conv["scene"] = "search"
        else:
            conv["scene"] = "tool_other"
    else:
        conv["scene"] = cmd

    conv["timers"] = timers
    conv["updated_at"] = now
    convs[conv_id] = conv
    save_state(state)
    ensure_daemon()

    if is_hook:
        if hook_event == "PreToolUse" or cmd == "tool":
            print(json.dumps({"decision": "allow"}))
        else:
            print("{}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        if "--hook" in sys.argv:
            print("{}")
