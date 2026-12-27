import os
import unittest

from tests import support

support.reset()
import api_core  # noqa: E402
from tools import store  # noqa: E402


def feed(st, user, reply, tools=(), llm_ms=900, tokens=1200, stt_ms=600, ts=1000.0, error=None):
    st.on_event({"type": "transcript", "role": "user", "text": user, "source": "voice", "lang": "en",
                 "stt_ms": stt_ms, "ts": ts})
    for i, (name, ok, ms) in enumerate(tools, start=1):
        st.on_event({"type": "tool", "phase": "start", "call_id": i, "name": name, "args": {"q": "x"}, "ts": ts})
        st.on_event({"type": "tool", "phase": "end", "call_id": i, "name": name, "ok": ok, "ms": ms,
                     "result": "done", "ts": ts})
    if error:
        st.on_event({"type": "error", "where": "llm", "message": error, "ts": ts})
    else:
        st.on_event({"type": "reply", "role": "assistant", "text": reply, "mood": "warm", "llm_ms": llm_ms,
                     "tokens": tokens, "ts": ts})


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.st = store.Store(":memory:")

    def test_a_turn_with_tools_is_saved_once(self):
        feed(self.st, "add a note", "Done, sir.", tools=[("add_note", True, 12)])
        h = self.st.history()
        self.assertEqual(h["total"], 1)
        item = h["items"][0]
        self.assertEqual((item["user_text"], item["reply"], item["tools"]), ("add a note", "Done, sir.", ["add_note"]))
        detail = self.st.turn(item["id"])
        self.assertEqual(detail["tool_calls"][0]["name"], "add_note")
        self.assertTrue(detail["tool_calls"][0]["ok"])
        self.assertIn("q", detail["tool_calls"][0]["args"])

    def test_llm_error_turn_is_recorded_with_error(self):
        feed(self.st, "hello", "", error="429 rate limit")
        item = self.st.history()["items"][0]
        self.assertEqual(item["error"], "429 rate limit")
        self.assertEqual(item["reply"], "")

    def test_newest_first_and_search_is_literal(self):
        feed(self.st, "first question", "one", ts=1.0)
        feed(self.st, "100% sure?", "two", ts=2.0)
        self.assertEqual([i["reply"] for i in self.st.history()["items"]], ["two", "one"])
        self.assertEqual(self.st.history(q="100%")["total"], 1)
        self.assertEqual(self.st.history(q="%")["total"], 1)       # % wildcard na, shudhu literal
        self.assertEqual(self.st.history(q="nothing here")["total"], 0)

    def test_metrics(self):
        for ms in (500, 700, 900, 1100, 3000):
            feed(self.st, "q", "a", llm_ms=ms, tokens=1000, tools=[("web_search", ms < 3000, 80)])
        m = self.st.metrics()
        self.assertEqual(m["turns"], 5)
        self.assertEqual(m["llm_ms"]["median"], 900)
        self.assertEqual(m["llm_ms"]["p95"], 3000)
        self.assertEqual(m["tool_calls"], 5)
        self.assertEqual(m["tool_failures"], 1)
        self.assertEqual(m["top_tools"][0]["name"], "web_search")
        self.assertEqual(m["tokens"]["avg"], 1000)

    def test_metrics_on_empty_store(self):
        m = self.st.metrics()
        self.assertEqual((m["turns"], m["llm_ms"]["median"], m["tokens"]["avg"]), (0, None, None))

    def test_clear_removes_everything(self):
        feed(self.st, "q", "a", tools=[("t", True, 1)])
        self.assertEqual(self.st.clear(), 1)
        self.assertEqual(self.st.history()["total"], 0)
        self.assertEqual(self.st.metrics()["tool_calls"], 0)

    def test_bad_events_never_raise(self):
        self.st.on_event({"type": "reply"})              # ts nei
        self.st.on_event({})
        self.st.on_event(None)

    def test_reply_without_user_text_is_still_stored(self):
        self.st.on_event({"type": "reply", "role": "assistant", "text": "hi", "ts": 5.0})
        self.assertEqual(self.st.history()["items"][0]["reply"], "hi")


class ApiCoreHistory(unittest.TestCase):
    def setUp(self):
        self._old = store._store
        store._store = store.Store(":memory:")

    def tearDown(self):
        store._store = self._old
        os.environ.pop("JARVIS_HISTORY", None)

    def test_api_functions(self):
        feed(store._store, "hi", "hello")
        self.assertEqual(api_core.history_list()["total"], 1)
        tid = api_core.history_list()["items"][0]["id"]
        self.assertEqual(api_core.history_turn(tid)["reply"], "hello")
        self.assertIsNone(api_core.history_turn(9999))
        self.assertEqual(api_core.metrics()["turns"], 1)
        self.assertEqual(api_core.history_clear()["deleted"], 1)

    def test_history_can_be_disabled(self):
        os.environ["JARVIS_HISTORY"] = "0"
        self.assertEqual(api_core.history_list(), {"enabled": False, "total": 0, "items": []})
        self.assertFalse(api_core.metrics()["enabled"])


if __name__ == "__main__":
    unittest.main()
