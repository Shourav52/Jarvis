"""SQLite history: conversation turns, tool calls and per-turn metrics (data/jarvis.db).

Event bus er subscriber hishebe kaj kore, tai engine er code bodlate hoy na. CLI (jarvis.py) ar server.py duita-i
ekhane lekhe. Privacy: shudhu tomar computer e thake; JARVIS_HISTORY=0 dile kichu save hoy na; dashboard theke clear kora jay.
"""
import os
import sqlite3
import statistics
import threading
import time

from .common import data_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    source TEXT, lang TEXT,
    user_text TEXT NOT NULL DEFAULT '',
    reply TEXT NOT NULL DEFAULT '',
    mood TEXT,
    stt_ms INTEGER, llm_ms INTEGER, tokens INTEGER,
    error TEXT
);
CREATE TABLE IF NOT EXISTS tool_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id INTEGER NOT NULL REFERENCES turns(id) ON DELETE CASCADE,
    ts REAL NOT NULL,
    name TEXT NOT NULL,
    ok INTEGER NOT NULL,
    ms INTEGER,
    args TEXT, result TEXT
);
CREATE INDEX IF NOT EXISTS idx_turns_ts ON turns(ts);
CREATE INDEX IF NOT EXISTS idx_tools_turn ON tool_calls(turn_id);
"""


def _pct(values, p):
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p * (len(values) - 1))))]


class Store:
    def __init__(self, path):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA)
        self._pending = None          # cholchhe emon turn: user kotha + tool call gulo
        self._starts = {}             # call_id -> args (tool start event theke)

    # ---------------------------------------------------------------- bus events
    def on_event(self, ev):
        """Bus callback. Kono error hole bus subscriber soriye dey, tai shob ekhane dhora hoy."""
        try:
            self._handle(ev)
        except Exception as e:                       # noqa: BLE001
            print(f"(history save hoyni: {e})")

    def _handle(self, ev):
        t = ev.get("type")
        with self._lock:
            if t == "transcript" and ev.get("role") == "user":
                self._pending = {"ts": ev["ts"], "text": ev.get("text", ""), "source": ev.get("source"),
                                 "lang": ev.get("lang"), "stt_ms": ev.get("stt_ms"), "tools": []}
                self._starts.clear()
            elif t == "tool" and ev.get("phase") == "start":
                self._starts[ev.get("call_id")] = ev.get("args") or {}
            elif t == "tool" and ev.get("phase") == "end" and self._pending is not None:
                self._pending["tools"].append((ev["ts"], ev.get("name"), 1 if ev.get("ok") else 0, ev.get("ms"),
                                               str(self._starts.pop(ev.get("call_id"), {}))[:400],
                                               str(ev.get("result", ""))[:300]))
            elif t == "reply" and ev.get("role") == "assistant":
                self._finish(ev, reply=ev.get("text", ""), error=None)
            elif t == "error" and ev.get("where") == "llm" and self._pending is not None:
                self._finish(ev, reply="", error=str(ev.get("message", ""))[:300])

    def _finish(self, ev, reply, error):
        p = self._pending or {"ts": ev["ts"], "text": "", "source": None, "lang": None, "stt_ms": None, "tools": []}
        self._pending = None
        cur = self._db.execute(
            "INSERT INTO turns (ts, source, lang, user_text, reply, mood, stt_ms, llm_ms, tokens, error) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (p["ts"], p["source"], p["lang"], p["text"], reply, ev.get("mood"), p["stt_ms"], ev.get("llm_ms"),
             ev.get("tokens"), error))
        for row in p["tools"]:
            self._db.execute("INSERT INTO tool_calls (turn_id, ts, name, ok, ms, args, result) VALUES (?,?,?,?,?,?,?)",
                             (cur.lastrowid, *row))
        self._db.commit()

    # ---------------------------------------------------------------- queries
    def history(self, limit=50, offset=0, q=""):
        limit, offset = max(1, min(int(limit), 200)), max(0, int(offset))
        where, args = "", []
        if q.strip():
            where = "WHERE t.user_text LIKE ? ESCAPE '\\' OR t.reply LIKE ? ESCAPE '\\'"
            like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            args = [like, like]
        with self._lock:
            total = self._db.execute(f"SELECT COUNT(*) FROM turns t {where}", args).fetchone()[0]
            rows = self._db.execute(
                f"SELECT t.*, (SELECT GROUP_CONCAT(name, ',') FROM tool_calls c WHERE c.turn_id = t.id) AS tools "
                f"FROM turns t {where} ORDER BY t.id DESC LIMIT ? OFFSET ?", [*args, limit, offset]).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["tools"] = d["tools"].split(",") if d["tools"] else []
            items.append(d)
        return {"total": total, "items": items}

    def turn(self, turn_id):
        with self._lock:
            r = self._db.execute("SELECT * FROM turns WHERE id = ?", (turn_id,)).fetchone()
            if r is None:
                return None
            calls = self._db.execute("SELECT name, ok, ms, args, result, ts FROM tool_calls WHERE turn_id = ? ORDER BY id",
                                     (turn_id,)).fetchall()
        d = dict(r)
        d["tool_calls"] = [dict(c, ok=bool(c["ok"])) for c in calls]
        return d

    def clear(self):
        with self._lock:
            self._db.execute("DELETE FROM tool_calls")
            n = self._db.execute("DELETE FROM turns").rowcount
            self._db.commit()
        return n

    def metrics(self):
        with self._lock:
            turns = self._db.execute("SELECT ts, stt_ms, llm_ms, tokens, error FROM turns").fetchall()
            tools = self._db.execute("SELECT name, COUNT(*) n, SUM(1 - ok) failed, AVG(ms) avg_ms "
                                     "FROM tool_calls GROUP BY name ORDER BY n DESC").fetchall()
        llm = [r["llm_ms"] for r in turns if r["llm_ms"]]
        stt = [r["stt_ms"] for r in turns if r["stt_ms"]]
        tok = [r["tokens"] for r in turns if r["tokens"]]
        per_day = {}
        for r in turns:
            day = time.strftime("%Y-%m-%d", time.localtime(r["ts"]))
            per_day[day] = per_day.get(day, 0) + 1
        calls = sum(t["n"] for t in tools)
        failed = sum(t["failed"] or 0 for t in tools)
        return {
            "turns": len(turns),
            "errors": sum(1 for r in turns if r["error"]),
            "tool_calls": calls,
            "tool_failures": failed,
            "llm_ms": {"median": statistics.median(llm) if llm else None, "p95": _pct(llm, 0.95)},
            "stt_ms": {"median": statistics.median(stt) if stt else None, "p95": _pct(stt, 0.95)},
            "tokens": {"avg": round(sum(tok) / len(tok)) if tok else None, "max": max(tok) if tok else None,
                       "total": sum(tok)},
            "top_tools": [{"name": t["name"], "count": t["n"], "failed": t["failed"] or 0,
                           "avg_ms": round(t["avg_ms"]) if t["avg_ms"] is not None else None} for t in tools[:8]],
            "per_day": [{"day": d, "turns": n} for d, n in sorted(per_day.items())[-14:]],
        }


_store = None
_store_lock = threading.Lock()


def enabled():
    return os.getenv("JARVIS_HISTORY", "1") != "0"


def get():
    """Process-wide store (data/jarvis.db). JARVIS_HISTORY=0 dile None."""
    global _store
    if not enabled():
        return None
    with _store_lock:
        if _store is None:
            _store = Store(data_path("jarvis.db"))
        return _store


def attach(bus):
    """Bus e recorder joray (ek bar-i). History off thakle kichu kore na."""
    st = get()
    if st is None or getattr(bus, "_history_attached", False):
        return False
    bus.subscribe(st.on_event)
    bus._history_attached = True
    return True
