"""Dashboard API er logic: token, origin, command, store, settings, system stats.

FastAPI chhara-i test kora jay (server.py shudhu er upor ekta patla wrapper).
"""
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import deque

from tools import career, common, notes
from tools import store as history_store
from tools.events import bus

ALLOWED_COMMANDS = ("text", "listen", "end_conversation", "mute", "unmute", "stop_speaking")
MAX_TEXT = 1000
DEFAULT_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173",
                   "http://localhost:4173", "http://127.0.0.1:4173"]
LOCAL_HOSTS = {"localhost", "127.0.0.1"}


# ------------------------------------------------------------------ auth
def get_or_create_token():
    """JARVIS_TOKEN (.env) ba data/.dashboard_token (prothom bar toiri, 600 permission)."""
    env = os.getenv("JARVIS_TOKEN", "").strip()
    if env:
        if len(env) < 16:
            raise ValueError("JARVIS_TOKEN must be at least 16 characters")
        return env
    path = common.data_path(".dashboard_token")
    if os.path.exists(path):
        saved = open(path, encoding="utf-8").read().strip()
        if len(saved) >= 20:
            return saved
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(token)
    return token


def token_ok(supplied, expected):
    if not supplied or not expected:
        return False
    return hmac.compare_digest(str(supplied).encode("utf-8"), str(expected).encode("utf-8"))


def bearer_token(header):
    if not header:
        return ""
    parts = header.split(None, 1)
    return parts[1].strip() if len(parts) == 2 and parts[0].lower() == "bearer" else ""


def allowed_origins():
    raw = os.getenv("JARVIS_ALLOWED_ORIGINS")
    if raw:
        return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
    return list(DEFAULT_ORIGINS)


def origin_ok(origin, allowed=None):
    """Browser theke ashle Origin allowed list e thakte hobe. Browser chhara client (curl) e Origin nei: token-i lage."""
    if not origin:
        return True
    allowed = allowed if allowed is not None else allowed_origins()
    return origin.rstrip("/") in allowed


def host_ok(host_header):
    """DNS rebinding thekate: Host shudhu localhost / 127.0.0.1."""
    return (host_header or "").split(":")[0].lower() in LOCAL_HOSTS


class RateLimiter:
    def __init__(self, max_events=20, per_seconds=10.0):
        self.max_events, self.per = max_events, per_seconds
        self._times, self._lock = deque(), threading.Lock()

    def allow(self, now=None):
        now = time.time() if now is None else now
        with self._lock:
            while self._times and now - self._times[0] > self.per:
                self._times.popleft()
            if len(self._times) >= self.max_events:
                return False
            self._times.append(now)
            return True


# ------------------------------------------------------------------ commands
def validate_command(cmd):
    """-> (clean, None) ba (None, error)."""
    if not isinstance(cmd, dict):
        return None, "command must be an object"
    kind = cmd.get("type")
    if kind not in ALLOWED_COMMANDS:
        return None, f"unknown command type: {kind!r}"
    if kind == "text":
        text = cmd.get("text")
        if not isinstance(text, str) or not text.strip():
            return None, "text is required"
        text = text.strip()
        if len(text) > MAX_TEXT:
            return None, f"text too long (max {MAX_TEXT} characters)"
        return {"type": "text", "text": text}, None
    return {"type": kind}, None


def execute_command(clean):
    """mute/unmute/stop shathe shathe, baki (text, listen, end) engine er queue te."""
    kind = clean["type"]
    if kind == "mute":
        bus.set_muted(True)
    elif kind == "unmute":
        bus.set_muted(False)
    elif kind == "stop_speaking":
        bus.request_stop()
        bus.emit("notice", level="info", message="Stopped speaking")
    elif not bus.push_command(clean):
        return {"ok": False, "error": "command queue is full"}
    return {"ok": True}


# ------------------------------------------------------------------ tasks / notes / memory / applications
def list_tasks():
    return notes._load_tasks()


def add_task(text, due=""):
    notes.add_task({"text": text, "due": due})
    return notes._load_tasks()[-1]


def set_task_done(task_id, done=True):
    tasks = notes._load_tasks()
    for t in tasks:
        if t["id"] == task_id:
            t["done"] = bool(done)
            notes._save_tasks(tasks)
            return t
    return None


def delete_task(task_id):
    tasks = notes._load_tasks()
    keep = [t for t in tasks if t["id"] != task_id]
    if len(keep) == len(tasks):
        return False
    notes._save_tasks(keep)
    return True


NOTE_RE = re.compile(r"^- \[(.+?)\] (.*)$")


def _note_lines():
    path = common.data_path("notes.md")
    if not os.path.exists(path):
        return []
    return [l.rstrip("\n") for l in open(path, encoding="utf-8") if l.strip()]


def list_notes():
    out = []
    for i, line in enumerate(_note_lines()):
        m = NOTE_RE.match(line)
        out.append({"index": i, "ts": m.group(1) if m else "", "text": m.group(2) if m else line})
    return out


def add_note(text):
    notes.add_note({"text": text})
    return list_notes()[-1]


def delete_note(index):
    lines = _note_lines()
    if not 0 <= index < len(lines):
        return False
    del lines[index]
    open(common.data_path("notes.md"), "w", encoding="utf-8").write("\n".join(lines) + ("\n" if lines else ""))
    return True


def list_memory():
    return [{"index": i, "text": l[2:] if l.startswith("- ") else l} for i, l in enumerate(notes._memory_lines())]


def add_memory(text):
    notes.remember({"fact": text})
    return list_memory()[-1] if list_memory() else None


def delete_memory(index):
    lines = notes._memory_lines()
    if not 0 <= index < len(lines):
        return False
    del lines[index]
    open(common.data_path("memory.md"), "w", encoding="utf-8").write("\n".join(lines) + ("\n" if lines else ""))
    return True


def list_applications():
    return career._apps()


def log_application(payload):
    career.log_application(payload)
    company = (payload.get("company") or "").lower()
    for a in reversed(career._apps()):
        if a["company"].lower() == company:
            return a
    return None


def update_application(app_id, patch):
    apps = career._apps()
    for a in apps:
        if a["id"] != app_id:
            continue
        if patch.get("status") in career.STATUSES:
            a["status"] = patch["status"]
            if a["status"] not in career.ACTIVE:
                a["follow_up"] = ""
        for key in ("notes", "link", "follow_up"):
            if patch.get(key) is not None:
                a[key] = str(patch[key])[:500]
        career._save(apps)
        return a
    return None


def delete_application(app_id):
    apps = career._apps()
    keep = [a for a in apps if a["id"] != app_id]
    if len(keep) == len(apps):
        return False
    career._save(keep)
    return True


# ------------------------------------------------------------------ history / metrics
def history_list(limit=50, offset=0, q=""):
    st = history_store.get()
    if st is None:
        return {"enabled": False, "total": 0, "items": []}
    return {"enabled": True, **st.history(limit, offset, q[:100])}


def history_turn(turn_id):
    st = history_store.get()
    return st.turn(turn_id) if st else None


def history_clear():
    st = history_store.get()
    return {"deleted": st.clear() if st else 0}


def metrics():
    st = history_store.get()
    return {"enabled": st is not None, **(st.metrics() if st else {})}


# ------------------------------------------------------------------ documents
def list_documents():
    folder = common.DOCS_DIR
    if not os.path.isdir(folder):
        return []
    out = []
    for name in os.listdir(folder):
        p = os.path.join(folder, name)
        if os.path.isfile(p) and not name.startswith("."):
            st = os.stat(p)
            out.append({"name": name, "size": st.st_size, "modified": int(st.st_mtime),
                        "ext": os.path.splitext(name)[1].lower()})
    return sorted(out, key=lambda d: d["modified"], reverse=True)


def _doc_path(name):
    """Shudhu documents/ folder er file; path trick (../) ba folder name na."""
    if not name or name != os.path.basename(name) or name.startswith("."):
        return None
    folder = os.path.realpath(common.DOCS_DIR)
    path = os.path.realpath(os.path.join(folder, name))
    return path if os.path.dirname(path) == folder and os.path.isfile(path) else None


def open_document(name, reveal=False):
    path = _doc_path(name)
    if path is None:
        return {"ok": False, "error": "document not found"}
    ok, err = common.launch(path, reveal=bool(reveal))
    return {"ok": ok, "error": err}


# ------------------------------------------------------------------ settings
def settings_file():
    return common.data_path("settings.json")


def load_persisted_settings(engine):
    """Server shuru te ager save kora setting engine e lagay (vul thakle skip)."""
    try:
        saved = json.load(open(settings_file(), encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    applied = {}
    for key, value in saved.items():
        try:
            applied.update(engine.apply_settings({key: value}))
        except ValueError:
            pass
    return applied


def update_settings(patch, engine):
    """ValueError: vul value. Engine bodlay + data/settings.json e save kore."""
    applied = engine.apply_settings(patch)
    try:
        saved = json.load(open(settings_file(), encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        saved = {}
    saved.update(applied)
    json.dump(saved, open(settings_file(), "w", encoding="utf-8"), indent=2)
    return engine.get_settings()


# ------------------------------------------------------------------ system stats
class StatsSampler:
    def __init__(self):
        self._last = None

    def sample(self):
        try:
            import psutil
        except ImportError:
            return {"error": "psutil not installed"}
        now = time.time()
        net = psutil.net_io_counters()
        down = up = 0.0
        if self._last and net:
            dt = max(now - self._last[0], 1e-3)
            down, up = (net.bytes_recv - self._last[1]) / dt / 1024, (net.bytes_sent - self._last[2]) / dt / 1024
        if net:
            self._last = (now, net.bytes_recv, net.bytes_sent)
        vm, du, battery = psutil.virtual_memory(), psutil.disk_usage("/"), None
        try:
            b = psutil.sensors_battery()
            battery = {"percent": round(b.percent), "plugged": bool(b.power_plugged)} if b else None
        except Exception:
            pass
        return {"cpu_percent": psutil.cpu_percent(interval=None), "ram_percent": vm.percent,
                "ram_used_gb": round(vm.used / 1e9, 1), "ram_total_gb": round(vm.total / 1e9, 1),
                "disk_percent": du.percent, "battery": battery,
                "net_down_kbps": round(max(down, 0.0), 1), "net_up_kbps": round(max(up, 0.0), 1), "ts": round(now, 3)}


def build_snapshot(engine=None, history_limit=120):
    snap = bus.snapshot(history_limit)
    snap["settings"] = engine.get_settings() if engine else None
    snap["engine_running"] = engine is not None
    return snap
