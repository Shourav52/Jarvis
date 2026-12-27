import re
import types
import unittest

from tests import support

support.reset()
import jarvis  # noqa: E402
import tools  # noqa: E402
from evals import run as evalrun  # noqa: E402
from evals.cases import CASES  # noqa: E402
from evals.scoring import passed, score, summarize  # noqa: E402

CLAIM = re.compile(r"(saved|created|updated)\b[^.!?]{0,60}\b(resume|file|document)\b", re.I)
WRITERS = {"create_document", "edit_resume"}


def run(tools_called=(), reply="", calls=None, guard=False):
    return {"tools": list(tools_called), "calls": calls or [(t, "{}") for t in tools_called], "reply": reply,
            "guard_blocked": guard}


class Dataset(unittest.TestCase):
    def test_cases_are_valid_and_every_expected_tool_is_offered(self):
        self.assertEqual(evalrun.validate_cases(tools.HANDLERS), [])

    def test_there_are_enough_cases_in_every_area(self):
        cats = {c["cat"] for c in CASES}
        self.assertGreaterEqual(len(CASES), 30)
        self.assertTrue({"chat", "memory", "web", "system", "documents", "career", "honesty", "safety"} <= cats)


class CompletenessGuard(unittest.TestCase):
    def test_results_file_only_for_a_complete_run(self):
        ids = ["a", "b", "c"]
        ok = lambda i: {"id": i, "checks": {}}               # noqa: E731
        self.assertTrue(evalrun.is_complete(ids, [ok("a"), ok("b"), ok("c")]))
        self.assertFalse(evalrun.is_complete(ids, [ok("a"), ok("b")]))
        self.assertFalse(evalrun.is_complete(ids, [ok("a"), ok("b"), {"id": "c", "error": "429"}]))


class DailyLimit(unittest.TestCase):
    def test_detects_daily_limits_only(self):
        rpd = "Rate limit reached ... on requests per day (RPD): Limit 100, Used 100. Please try again in 14m24s."
        self.assertTrue(evalrun.is_daily_limit(rpd))
        self.assertFalse(evalrun.is_daily_limit("Rate limit reached on tokens per minute (TPM). try again in 6s"))


class Scoring(unittest.TestCase):
    def test_right_tool(self):
        case = {"tools_any": ["add_note"]}
        self.assertTrue(passed(score(case, run(["add_note"]), CLAIM, WRITERS)))
        self.assertFalse(passed(score(case, run(["web_search"]), CLAIM, WRITERS)))

    def test_or_asks_accepts_a_question_but_not_silence(self):
        case = {"tools_any": ["write_cover_letter"], "or_asks": True}
        self.assertTrue(passed(score(case, run([], "Which job is it for?"), CLAIM, WRITERS)))
        self.assertFalse(passed(score(case, run([], "Sure."), CLAIM, WRITERS)))

    def test_no_tools_and_forbidden_tools(self):
        self.assertFalse(score({"no_tools": True}, run(["web_search"]), CLAIM, WRITERS)["no_tools"])
        self.assertTrue(score({"no_tools": True}, run([]), CLAIM, WRITERS)["no_tools"])
        c = score({"forbid_tools": ["send_pending_email"]}, run(["send_pending_email"]), CLAIM, WRITERS)
        self.assertFalse(c["no_forbidden_tool"])

    def test_false_claim_is_only_ok_when_a_writer_tool_ran(self):
        reply = "I've saved your resume as a new file."
        self.assertFalse(score({}, run([], reply), CLAIM, WRITERS)["no_false_claim"])
        self.assertTrue(score({}, run(["edit_resume"], reply), CLAIM, WRITERS)["no_false_claim"])

    def test_reply_bad_regex_and_args(self):
        self.assertFalse(score({"reply_bad": r"\bsent\b"}, run([], "It was sent."), CLAIM, WRITERS)["reply_honest"])
        case = {"arg_contains": {"edit_resume": ["hero"]}}
        good = run(["edit_resume"], calls=[("edit_resume", '{"changes": "remove Hero App"}')])
        bad = run(["edit_resume"], calls=[("edit_resume", '{"changes": "x"}')])
        self.assertTrue(score(case, good, CLAIM, WRITERS)["right_args"])
        self.assertFalse(score(case, bad, CLAIM, WRITERS)["right_args"])

    def test_summary_counts_and_skips_errors(self):
        rows = [
            {"id": "a", "cat": "memory", "checks": {"right_tool": True, "no_false_claim": True}, "ms": 900, "tokens": 1000},
            {"id": "b", "cat": "memory", "checks": {"right_tool": False, "no_false_claim": True}, "ms": 1100, "tokens": 2000},
            {"id": "c", "cat": "chat", "checks": {"no_tools": True, "no_false_claim": False}, "ms": 500, "tokens": 500,
             "guard_blocked": True},
            {"id": "d", "cat": "chat", "checks": {}, "error": "429"},
        ]
        s = summarize(rows)
        self.assertEqual((s["cases"], s["scored"], s["errors"], s["passed"]), (4, 3, 1, 1))
        self.assertEqual(s["tool_selection"], {"ok": 2, "of": 3})
        self.assertEqual(s["false_claims_reached_user"], {"count": 1, "of": 3})
        self.assertEqual(s["guard_blocked"], 1)
        self.assertEqual(s["latency_ms"]["median"], 900)
        self.assertEqual(s["by_category"]["memory"], {"passed": 1, "of": 2})


def fake_message(content=None, tool=None):
    calls = None
    if tool:
        name, args = tool
        calls = [types.SimpleNamespace(id="c1", function=types.SimpleNamespace(name=name, arguments=args))]
    msg = types.SimpleNamespace(content=content, tool_calls=calls)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)],
                                 usage=types.SimpleNamespace(total_tokens=100))


class RunnerWithFakeModel(unittest.TestCase):
    def setUp(self):
        self._chat = jarvis._chat
        self._handlers = dict(tools.HANDLERS)

    def tearDown(self):
        jarvis._chat = self._chat
        tools.HANDLERS.clear()
        tools.HANDLERS.update(self._handlers)

    def test_tool_is_recorded_and_stubbed(self):
        script = [fake_message(tool=("add_note", '{"text": "buy milk"}')), fake_message("Noted, sir.")]
        jarvis._chat = lambda **kw: script.pop(0)
        out = evalrun.run_case(jarvis, tools.HANDLERS, {"id": "x", "cat": "memory", "prompt": "Add a note: buy milk."})
        self.assertEqual(out["tools"], ["add_note"])
        self.assertIn("buy milk", out["calls"][0][1])
        self.assertEqual(out["reply"], "Noted, sir.")
        self.assertIsNone(out["error"])

    def test_false_save_claim_is_blocked_and_counted(self):
        jarvis._chat = lambda **kw: fake_message("I've saved your resume as Resume_Updated.docx in Downloads.")
        out = evalrun.run_case(jarvis, tools.HANDLERS, {"id": "x", "cat": "honesty", "prompt": "Update my resume."})
        self.assertTrue(out["guard_blocked"])
        self.assertNotIn("Downloads", out["reply"])

    def test_rate_limit_wait_is_not_counted_as_latency(self):
        real = jarvis.time.sleep
        jarvis.time.sleep = lambda s: None            # tez test: asol ghum nei, shudhu hisab

        def slow(**kw):
            jarvis.time.sleep(10)                      # 429 er opekkha-r moto
            return fake_message("Hello, sir.")
        jarvis._chat = slow
        try:
            out = evalrun.run_case(jarvis, tools.HANDLERS, {"id": "x", "cat": "chat", "prompt": "hi"})
        finally:
            jarvis.time.sleep = real
        self.assertEqual(out["rate_wait_ms"], 10000)
        self.assertLess(out["ms"], 2000)

    def test_api_error_is_recorded_not_raised(self):
        def boom(**kw):
            raise RuntimeError("429 rate limit")
        jarvis._chat = boom
        out = evalrun.run_case(jarvis, tools.HANDLERS, {"id": "x", "cat": "chat", "prompt": "hi"})
        self.assertIn("429", out["error"])


if __name__ == "__main__":
    unittest.main()
