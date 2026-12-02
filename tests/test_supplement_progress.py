import unittest
from pbradar.supplement import format_duration, stage_status

class ProgressTests(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(format_duration(-1), "00:00")
        self.assertEqual(format_duration(65), "01:05")
        self.assertEqual(format_duration(3601), "01:00:01")

    def test_stage_estimate_and_overrun(self):
        stage = dict(index=4,total=7,source="DIM.RIA",deadline=135,budget=35)
        self.assertIn("Етап 4/7",stage_status(stage,110))
        self.assertIn("02:10",stage_status(stage,110))
        self.assertIn("завершення поточного запиту",stage_status(stage,140))
        self.assertIn("01:45",stage_status(stage,140))
        self.assertIn("зупинка",stage_status(stage,110,stopping=True))
