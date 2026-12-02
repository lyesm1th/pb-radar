import unittest
from pbradar.lun import canonical_profile, interleave_profiles

class RegionalQueueTests(unittest.TestCase):
    def test_fair_and_unique(self):
        self.assertEqual(list(interleave_profiles([["a","b","c"],["d","a","e"],["f"]])),
                         ["a","d","f","b","e","c"])
    def test_canonical(self):
        self.assertEqual(canonical_profile("/uk/ріел"),canonical_profile("https://lun.ua/uk/%D1%80%D1%96%D0%B5%D0%BB"))
        self.assertFalse(canonical_profile("https://evil.example/uk/demo"))
        self.assertFalse(canonical_profile("https://lun.ua/uk/demo?secret=1"))
