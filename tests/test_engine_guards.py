import unittest

from tests import support

support.reset()
import jarvis  # noqa: E402  (needs the stubs from tests.support)
from tools import select_tools  # noqa: E402


class FileClaimGuard(unittest.TestCase):
    def test_false_claims_are_caught(self):
        for text in (
            "I’ve saved an updated version of your resume as Resume_Updated.docx in your Downloads folder, sir.",
            "Got it, sir. I’ve drafted an updated resume for you and saved it as Resume_Updated.docx.",
            "Added a new project entry and saved the file.",
        ):
            self.assertTrue(jarvis.FILE_CLAIM.search(text), text)

    def test_normal_replies_pass(self):
        for text in (
            "Sorry, sir, no file matching parking module shows up.",
            "Want me to tailor your resume for a specific role, sir?",
            "I can pull the text, make the changes, and save a new version for you.",
            "You have two open tasks, sir.",
        ):
            self.assertFalse(jarvis.FILE_CLAIM.search(text), text)


class SpeechNoiseFilter(unittest.TestCase):
    class R:
        text = "Ciao! What time is it"

    def make(self, segs):
        r = self.R()
        r.segments = segs
        return r

    def test_drops_only_noise_segments(self):
        noise = {"text": "Ciao!", "no_speech_prob": 0.8, "avg_logprob": -1.4}
        speech = {"text": "What time is it", "no_speech_prob": 0.01, "avg_logprob": -0.2}
        self.assertEqual(jarvis._speech_text(self.make([noise, speech])), "What time is it")
        self.assertEqual(jarvis._speech_text(self.make([noise])), "")
        self.assertEqual(jarvis._speech_text(self.make([speech])), "Ciao! What time is it")


class ToolRouting(unittest.TestCase):
    def test_resume_requests_get_the_resume_editor(self):
        tools, prompt, _ = select_tools("so update my resume", set())
        self.assertIn("edit_resume", [t["function"]["name"] for t in tools])
        self.assertIn("NEVER say a resume or any file was", prompt)


if __name__ == "__main__":
    unittest.main()

