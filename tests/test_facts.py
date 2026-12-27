import os
import tempfile
import unittest

from tests import support

support.reset()
from tools import career, common, facts  # noqa: E402


class FactsGrounding(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        common.DATA_DIR = self.tmp
        career.resume_text = lambda limit=6000: ("Shorov Saha\nProjects\n- Hero App\n" * 8, "Resume.docx")
        self.sent = {}

        def fake_llm(system, user, *a, **k):
            self.sent["system"], self.sent["user"] = system, user
            return self.reply
        career.llm_write = fake_llm
        career.create_document = lambda a: f"Saved {a['title']}."

    def test_facts_file_is_created_with_bike_parking_truths(self):
        text = facts.facts_text()
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "profile_facts.md")))
        self.assertIn("PRE-TRAINED", text)
        self.assertIn("NOT true", text)

    def test_facts_reach_the_edit_prompt(self):
        self.reply = "# Name\n" + "line\n" * 60 + "---NOTES---\nok"
        out = career.edit_resume({"changes": "remove Hero App, add the bike parking project"})
        self.assertIn("Saved Resume updated", out)
        self.assertIn("Bike-parking-backend", self.sent["user"])
        self.assertIn("NEEDS_DETAILS", self.sent["system"])

    def test_unknown_project_is_refused_not_invented(self):
        self.reply = "NEEDS_DETAILS"
        out = career.edit_resume({"changes": "add my chess engine project"})
        self.assertTrue(out.startswith("NOT DONE"))

    def test_placeholder_inside_a_full_resume_is_refused(self):
        self.reply = "# Name\n" + "line\n" * 60 + "Chess Engine Project\nNEEDS_DETAILS\n---NOTES---\nadded"
        out = career.edit_resume({"changes": "add my chess engine project"})
        self.assertTrue(out.startswith("NOT DONE"))
        self.assertNotIn("Saved", out)


if __name__ == "__main__":
    unittest.main()
