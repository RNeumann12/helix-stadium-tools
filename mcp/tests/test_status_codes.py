"""Tests for human-readable device status explanations."""

import unittest

from helix_mcp.status_codes import explain_status


class TestExplainStatus(unittest.TestCase):
    def test_known_invalid_routing(self):
        res = explain_status((-4, 1))
        self.assertIsNotNone(res)
        self.assertIn("Invalid routing", res["message"])
        self.assertIn("add_parallel_path", res["hint"])
        self.assertEqual(res["raw_status"], [-4, 1])

    def test_code_only_fallback(self):
        res = explain_status((-3, 0))
        self.assertIsNotNone(res)
        self.assertIn("not found", res["message"].lower())
        self.assertIsNone(res["hint"])

    def test_unknown_code_generic(self):
        res = explain_status((-99, 7))
        self.assertIsNotNone(res)
        self.assertIn("rejected", res["message"].lower())
        self.assertEqual(res["raw_status"], [-99, 7])

    def test_zero_status_is_not_an_error(self):
        self.assertIsNone(explain_status((0, 0)))
        self.assertIsNone(explain_status(()))

    def test_non_numeric_status_tolerated(self):
        self.assertIsNone(explain_status(None))
        self.assertIsNone(explain_status("oops"))


if __name__ == "__main__":
    unittest.main()
