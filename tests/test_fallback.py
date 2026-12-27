import time
import types
import unittest

from tests import support

support.reset()
import jarvis  # noqa: E402


class Limit(Exception):
    pass


def ok_response():
    msg = types.SimpleNamespace(content="Hi.", tool_calls=None)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)],
                                 usage=types.SimpleNamespace(total_tokens=10))


class ModelFallback(unittest.TestCase):
    def setUp(self):
        self.saved = (jarvis.client, jarvis.RATE_LIMIT, jarvis.LLM_FALLBACK_MODEL, jarvis._primary_blocked_until)
        self.models = []

        def create(**kw):
            self.models.append(kw["model"])
            if kw["model"] == jarvis.LLM_MODEL:
                raise Limit("Rate limit ... requests per day (RPD): Limit 100, Used 100. Please try again in 14m24s.")
            return ok_response()
        jarvis.client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create)))
        jarvis.RATE_LIMIT = Limit
        jarvis.LLM_FALLBACK_MODEL = "small-model"
        jarvis._primary_blocked_until = 0.0

    def tearDown(self):
        jarvis.client, jarvis.RATE_LIMIT, jarvis.LLM_FALLBACK_MODEL, jarvis._primary_blocked_until = self.saved

    def test_daily_limit_switches_to_the_fallback_model_and_remembers_it(self):
        jarvis._chat(model=jarvis.LLM_MODEL, messages=[])
        self.assertEqual(self.models, [jarvis.LLM_MODEL, "small-model"])
        jarvis._chat(model=jarvis.LLM_MODEL, messages=[])
        self.assertEqual(self.models[2:], ["small-model"])          # abar boro model e chesta kore na

    def test_without_a_fallback_the_error_still_surfaces(self):
        jarvis.LLM_FALLBACK_MODEL = ""
        with self.assertRaises(Limit):
            jarvis._chat(model=jarvis.LLM_MODEL, messages=[])

    def test_retry_seconds_understands_hours_minutes_seconds(self):
        self.assertEqual(jarvis._retry_seconds("try again in 14m24s"), 864)
        self.assertEqual(jarvis._retry_seconds("try again in 1h2m3.5s"), 3723.5)
        self.assertEqual(jarvis._retry_seconds("try again in 6s"), 6)


if __name__ == "__main__":
    unittest.main()
