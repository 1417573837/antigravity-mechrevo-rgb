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

STATE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "AntigravityMechrevoRGB")
STATE_FILE = os.path.join(STATE_DIR, "state.json")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DAEMON_SCRIPT = os.path.join(SCRIPT_DIR, "rgb_daemon.py")
MUTEX_NAME = "Local\\AntigravityMechrevoRGBDaemonMutex"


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
    if should_focus:
        state["focusedConversationId"] = conv_id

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
        elif tname == "run_command":
            conv["scene"] = "command"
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
