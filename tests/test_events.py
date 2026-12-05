import unittest

from tests import support  # noqa: F401  (stub age)
from tools.events import EventBus, summarize


class EventBusTests(unittest.TestCase):
    def setUp(self):
        self.bus = EventBus(history=5)

    def test_emit_stores_history_with_increasing_seq(self):
        a = self.bus.emit("notice", message="a")
        b = self.bus.emit("notice", message="b")
        self.assertEqual((a["seq"], b["seq"]), (1, 2))
        self.assertEqual([e["message"] for e in self.bus.history()], ["a", "b"])

    def test_level_events_are_not_stored(self):
        self.bus.emit("level", store=False, value=0.5)
        self.assertEqual(self.bus.history(), [])

    def test_history_is_capped_and_filterable(self):
        for i in range(8):
            self.bus.emit("notice", n=i)
        self.assertEqual(len(self.bus.history()), 5)
        self.assertEqual([e["n"] for e in self.bus.history(after_seq=6)], [6, 7])
        self.assertEqual(len(self.bus.history(limit=2)), 2)

    def test_subscribe_unsubscribe(self):
        got = []
        sid = self.bus.subscribe(got.append)
        self.bus.emit("notice", message="x")
        self.bus.unsubscribe(sid)
        self.bus.emit("notice", message="y")
        self.assertEqual([e["message"] for e in got], ["x"])
        self.assertEqual(self.bus.subscriber_count(), 0)

    def test_failing_subscriber_is_dropped_and_never_breaks_the_engine(self):
        def boom(ev):
            raise RuntimeError("client gone")
        self.bus.subscribe(boom)
        self.bus.emit("notice", message="x")           # exception bahire ashe na
        self.assertEqual(self.bus.subscriber_count(), 0)

    def test_state_event_only_on_change(self):
        self.bus.set_state("listening")
        self.bus.set_state("listening")
        self.bus.set_state("thinking")
        self.assertEqual([e["state"] for e in self.bus.history() if e["type"] == "state"], ["listening", "thinking"])

    def test_mute_and_unmute(self):
        self.bus.set_muted(True)
        self.assertTrue(self.bus.muted)
        self.assertEqual(self.bus.state, "muted")
        self.bus.set_muted(True)                       # abar mute: notun event nei
        self.assertEqual(len([e for e in self.bus.history() if e["type"] == "notice"]), 1)
        self.bus.set_muted(False)
        self.assertEqual(self.bus.state, "idle")

    def test_command_queue_order_and_limit(self):
        small = EventBus(max_commands=2)
        self.assertTrue(small.push_command({"type": "a"}))
        self.assertTrue(small.push_command({"type": "b"}))
        self.assertFalse(small.push_command({"type": "c"}))
        self.assertTrue(small.has_command())
        self.assertEqual([small.pop_command()["type"], small.pop_command()["type"]], ["a", "b"])
        self.assertIsNone(small.pop_command())
        self.assertFalse(small.has_command())

    def test_stop_flag(self):
        self.assertFalse(self.bus.stop_flag)
        self.bus.request_stop()
        self.assertTrue(self.bus.stop_flag)
        self.bus.clear_stop()
        self.assertFalse(self.bus.stop_flag)

    def test_snapshot(self):
        self.bus.emit("notice", message="x")
        snap = self.bus.snapshot()
        self.assertEqual(snap["state"], "idle")
        self.assertEqual(len(snap["history"]), 1)

    def test_call_ids_are_unique(self):
        self.assertNotEqual(self.bus.next_call_id(), self.bus.next_call_id())


class SummarizeTests(unittest.TestCase):
    def test_hides_secrets_and_shortens_long_values(self):
        out = summarize({"api_key": "sk-123", "password": "x", "content": "a" * 500, "items": [1, 2, 3], "n": 5})
        self.assertEqual(out["api_key"], "***")
        self.assertEqual(out["password"], "***")
        self.assertLess(len(out["content"]), 120)
        self.assertEqual(out["items"], "[3 items]")
        self.assertEqual(out["n"], 5)

    def test_non_dict(self):
        self.assertEqual(summarize(None), {})


if __name__ == "__main__":
    unittest.main()

    