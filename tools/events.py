"""Event bus: Jarvis engine <-> dashboard. Thread-safe, shudhu standard library.

Engine event 'emit' kore (state, transcript, reply, tool, level, notice, error ...).
Dashboard (FastAPI/WebSocket) oi event gulo subscribe kore. Dashboard theke ashe command (text, listen ...),
engine seta command queue theke nei.
"""
import itertools
import threading
import time
from collections import deque

SECRET_WORDS = ("password", "passwd", "secret", "token", "api_key", "apikey", "authorization")


def _short(value, n=80):
    if isinstance(value, str):
        return value if len(value) <= n else value[:n].rstrip() + f"... [{len(value)} chars]"
    if isinstance(value, (list, tuple, set)):
        return f"[{len(value)} items]"
    if isinstance(value, dict):
        return f"{{{len(value)} keys}}"
    return value


def summarize(args):
    """Tool er argument dashboard e dekhanor jonno chhoto kore (boro content/secret dekhay na)."""
    if not isinstance(args, dict):
        return {}
    out = {}
    for k, v in args.items():
        k = str(k)
        out[k] = "***" if any(w in k.lower() for w in SECRET_WORDS) else _short(v, 200 if k == "query" else 80)
    return out


class EventBus:
    def __init__(self, history=400, max_commands=50):
        self._lock = threading.RLock()
        self._subs = {}
        self._sub_ids = itertools.count(1)
        self._call_ids = itertools.count(1)
        self._history = deque(maxlen=history)
        self._seq = 0
        self._commands = deque()
        self._max_commands = max_commands
        self._stop = False
        self.state = "idle"
        self.muted = False
        self.shutdown = False
        self.server_mode = False
        self.info = {}

    # ---------------------------------------------------------------- events
    def emit(self, type, store=True, **data):
        """Event pathay. Kono subscriber fail korleo engine atke na. store=False: history te rakhe na (level)."""
        with self._lock:
            self._seq += 1
            ev = {"seq": self._seq, "ts": round(time.time(), 3), "type": type, **data}
            if store:
                self._history.append(ev)
            subs = list(self._subs.items())
        for sid, cb in subs:
            try:
                cb(ev)
            except Exception:
                with self._lock:
                    self._subs.pop(sid, None)       # kharap subscriber soriye dei
        return ev

    def subscribe(self, callback):
        sid = next(self._sub_ids)
        with self._lock:
            self._subs[sid] = callback
        return sid

    def unsubscribe(self, sid):
        with self._lock:
            self._subs.pop(sid, None)

    def subscriber_count(self):
        with self._lock:
            return len(self._subs)

    def history(self, after_seq=0, limit=None):
        with self._lock:
            items = [e for e in self._history if e["seq"] > after_seq]
        return items[-limit:] if limit else items

    def next_call_id(self):
        return next(self._call_ids)

    # ---------------------------------------------------------------- state
    def set_state(self, state):
        with self._lock:
            if state == self.state:
                return
            self.state = state
        self.emit("state", state=state)

    def set_muted(self, flag):
        flag = bool(flag)
        with self._lock:
            changed = flag != self.muted
            self.muted = flag
        if changed:
            self.emit("notice", level="info", message="Muted" if flag else "Unmuted")
            self.set_state("muted" if flag else "idle")

    # ---------------------------------------------------------------- commands (dashboard -> engine)
    def push_command(self, cmd):
        with self._lock:
            if len(self._commands) >= self._max_commands:
                return False
            self._commands.append(cmd)
        return True

    def has_command(self):
        with self._lock:
            return bool(self._commands)

    def pop_command(self):
        with self._lock:
            return self._commands.popleft() if self._commands else None

    # ---------------------------------------------------------------- stop speaking
    def request_stop(self):
        self._stop = True

    def clear_stop(self):
        self._stop = False

    @property
    def stop_flag(self):
        return self._stop

    # ---------------------------------------------------------------- snapshot
    def snapshot(self, history_limit=120):
        return {
            "state": self.state,
            "muted": self.muted,
            "server_mode": self.server_mode,
            "seq": self._seq,
            "info": dict(self.info),
            "history": self.history(limit=history_limit),
        }


bus = EventBus()
