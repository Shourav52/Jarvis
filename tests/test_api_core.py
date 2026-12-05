import json
import os
import stat
import unittest

from tests import support
from tools import common
from tools.events import bus

import api_core


class FakeEngine:
    def __init__(self):
        self.applied = []

    def apply_settings(self, patch):
        if patch.get("tts_backend") not in (None, "edge", "groq", "mac"):
            raise ValueError("invalid setting")
        self.applied.append(patch)
        return dict(patch)

    def get_settings(self):
        return {"tts_backend": "edge", "info": {}}


class AuthTests(unittest.TestCase):
    def setUp(self):
        support.reset()
        os.environ.pop("JARVIS_TOKEN", None)

    def test_token_is_created_once_and_private(self):
        t1 = api_core.get_or_create_token()
        t2 = api_core.get_or_create_token()
        self.assertEqual(t1, t2)
        self.assertGreaterEqual(len(t1), 32)
        mode = stat.S_IMODE(os.stat(common.data_path(".dashboard_token")).st_mode)
        self.assertEqual(mode, 0o600)

    def test_env_token_wins_but_must_be_long(self):
        os.environ["JARVIS_TOKEN"] = "x" * 20
        try:
            self.assertEqual(api_core.get_or_create_token(), "x" * 20)
            os.environ["JARVIS_TOKEN"] = "short"
            with self.assertRaises(ValueError):
                api_core.get_or_create_token()
        finally:
            os.environ.pop("JARVIS_TOKEN", None)

    def test_token_ok(self):
        self.assertTrue(api_core.token_ok("abc", "abc"))
        for bad in ("", None, "abd", "abcd"):
            self.assertFalse(api_core.token_ok(bad, "abc"))
        self.assertFalse(api_core.token_ok("abc", ""))

    def test_bearer_parsing(self):
        self.assertEqual(api_core.bearer_token("Bearer secret"), "secret")
        self.assertEqual(api_core.bearer_token("bearer secret"), "secret")
        for bad in (None, "", "secret", "Basic secret", "Bearer"):
            self.assertEqual(api_core.bearer_token(bad), "")

    def test_origin_rules(self):
        self.assertTrue(api_core.origin_ok(None))
        self.assertTrue(api_core.origin_ok("http://localhost:5173"))
        self.assertTrue(api_core.origin_ok("http://localhost:5173/"))
        self.assertFalse(api_core.origin_ok("https://evil.example"))
        self.assertFalse(api_core.origin_ok("http://localhost:9999"))
        os.environ["JARVIS_ALLOWED_ORIGINS"] = "https://jarvis.example, app://jarvis"
        try:
            self.assertTrue(api_core.origin_ok("app://jarvis"))
            self.assertFalse(api_core.origin_ok("http://localhost:5173"))
        finally:
            os.environ.pop("JARVIS_ALLOWED_ORIGINS", None)

    def test_host_rules_block_dns_rebinding(self):
        self.assertTrue(api_core.host_ok("localhost:8765"))
        self.assertTrue(api_core.host_ok("127.0.0.1"))
        self.assertFalse(api_core.host_ok("evil.example:8765"))
        self.assertFalse(api_core.host_ok(""))

    def test_rate_limiter(self):
        rl = api_core.RateLimiter(max_events=3, per_seconds=10)
        self.assertEqual([rl.allow(now=t) for t in (0, 1, 2, 3)], [True, True, True, False])
        self.assertTrue(rl.allow(now=11))


class CommandTests(unittest.TestCase):
    def setUp(self):
        support.reset()

    def test_validation(self):
        self.assertEqual(api_core.validate_command({"type": "text", "text": "  hi  "}), ({"type": "text", "text": "hi"}, None))
        self.assertEqual(api_core.validate_command({"type": "mute", "junk": 1})[0], {"type": "mute"})
        for bad in (None, [], {"type": "rm -rf"}, {"type": "text"}, {"type": "text", "text": "  "},
                    {"type": "text", "text": 5}, {"type": "text", "text": "x" * 1001}):
            clean, error = api_core.validate_command(bad)
            self.assertIsNone(clean)
            self.assertTrue(error)

    def test_mute_unmute_and_stop_are_immediate(self):
        api_core.execute_command({"type": "mute"})
        self.assertTrue(bus.muted)
        api_core.execute_command({"type": "unmute"})
        self.assertFalse(bus.muted)
        api_core.execute_command({"type": "stop_speaking"})
        self.assertTrue(bus.stop_flag)

    def test_text_listen_end_go_to_the_engine_queue(self):
        for cmd in ({"type": "text", "text": "hello"}, {"type": "listen"}, {"type": "end_conversation"}):
            self.assertEqual(api_core.execute_command(cmd), {"ok": True})
        self.assertEqual([bus.pop_command()["type"] for _ in range(3)], ["text", "listen", "end_conversation"])

    def test_queue_full(self):
        for _ in range(60):
            last = api_core.execute_command({"type": "listen"})
        self.assertFalse(last["ok"])


class StoreTests(unittest.TestCase):
    def setUp(self):
        support.reset()

    def test_tasks(self):
        t = api_core.add_task("finish report", "friday")
        self.assertEqual((t["text"], t["due"], t["done"]), ("finish report", "friday", False))
        self.assertEqual(api_core.set_task_done(t["id"], True)["done"], True)
        self.assertIsNone(api_core.set_task_done(999))
        self.assertTrue(api_core.delete_task(t["id"]))
        self.assertFalse(api_core.delete_task(t["id"]))
        self.assertEqual(api_core.list_tasks(), [])

    def test_notes_delete_by_index(self):
        api_core.add_note("first")
        api_core.add_note("second")
        self.assertEqual([n["text"] for n in api_core.list_notes()], ["first", "second"])
        self.assertTrue(api_core.delete_note(0))
        self.assertEqual([n["text"] for n in api_core.list_notes()], ["second"])
        self.assertFalse(api_core.delete_note(5))
        self.assertFalse(api_core.delete_note(-1))

    def test_memory(self):
        api_core.add_memory("Prefers short answers")
        api_core.add_memory("Uses a Mac")
        self.assertEqual([m["text"] for m in api_core.list_memory()], ["Prefers short answers", "Uses a Mac"])
        self.assertTrue(api_core.delete_memory(0))
        self.assertEqual([m["text"] for m in api_core.list_memory()], ["Uses a Mac"])
        self.assertFalse(api_core.delete_memory(3))

    def test_applications(self):
        app = api_core.log_application({"company": "Acme", "role": "React Intern"})
        self.assertEqual((app["company"], app["status"]), ("Acme", "applied"))
        done = api_core.update_application(app["id"], {"status": "rejected", "notes": "no reply"})
        self.assertEqual((done["status"], done["notes"]), ("rejected", "no reply"))
        self.assertIsNone(api_core.update_application(999, {"status": "offer"}))
        api_core.update_application(app["id"], {"status": "not-a-status"})
        self.assertEqual(api_core.list_applications()[0]["status"], "rejected")
        self.assertTrue(api_core.delete_application(app["id"]))
        self.assertFalse(api_core.delete_application(app["id"]))

    def test_documents_only_inside_the_documents_folder(self):
        with open(os.path.join(common.DOCS_DIR, "deck.pptx"), "wb") as f:
            f.write(b"x")
        with open(os.path.join(common.DATA_DIR, "secret.txt"), "w") as f:
            f.write("secret")
        self.assertEqual([d["name"] for d in api_core.list_documents()], ["deck.pptx"])
        opened = []
        original = common.launch
        common.launch = lambda path, reveal=False: (opened.append((path, reveal)), (True, ""))[1]
        try:
            self.assertTrue(api_core.open_document("deck.pptx", reveal=True)["ok"])
            for bad in ("../data/secret.txt", "/etc/passwd", "missing.pdf", "", ".hidden", "sub/deck.pptx"):
                self.assertFalse(api_core.open_document(bad)["ok"], bad)
        finally:
            common.launch = original
        self.assertEqual(len(opened), 1)
        self.assertTrue(opened[0][1])


class SettingsTests(unittest.TestCase):
    def setUp(self):
        support.reset()

    def test_update_persists_and_reloads(self):
        api_core.update_settings({"tts_backend": "mac"}, FakeEngine())
        self.assertEqual(json.load(open(api_core.settings_file()))["tts_backend"], "mac")
        fresh = FakeEngine()
        api_core.load_persisted_settings(fresh)
        self.assertEqual(fresh.applied, [{"tts_backend": "mac"}])

    def test_invalid_value_raises_and_is_not_saved(self):
        with self.assertRaises(ValueError):
            api_core.update_settings({"tts_backend": "robot"}, FakeEngine())
        self.assertFalse(os.path.exists(api_core.settings_file()))


class StatsTests(unittest.TestCase):
    def test_sampler_shape(self):
        s = api_core.StatsSampler()
        s.sample()
        second = s.sample()
        if "error" in second:
            self.skipTest("psutil not installed")
        for key in ("cpu_percent", "ram_percent", "disk_percent", "net_down_kbps", "net_up_kbps"):
            self.assertIn(key, second)


if __name__ == "__main__":
    unittest.main()
    