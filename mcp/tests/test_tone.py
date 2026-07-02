"""Tone-knowledge layer tests against the checked-in data file."""

import unittest

from helix_mcp.catalog import ModelCatalog
from helix_mcp.tone import ToneKnowledge


class TestToneKnowledge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = ToneKnowledge.load()

    def test_loads_recipes_and_conventions(self):
        self.assertTrue(self.t.recipes)
        self.assertGreaterEqual(len(self.t.recipes), 16)
        self.assertIn("Noise Gate", self.t.chain_conventions)

    def test_find_recipes_by_tag_and_name(self):
        self.assertTrue(self.t.find_recipes("metal"))
        self.assertTrue(self.t.find_recipes("ambient"))
        self.assertTrue(self.t.find_recipes("shoegaze"))
        self.assertTrue(self.t.find_recipes("country"))
        self.assertTrue(self.t.find_recipes("jazz"))
        self.assertEqual(self.t.find_recipes("no-such-genre-xyz"), [])

    def test_find_recipes_empty_returns_all(self):
        self.assertEqual(len(self.t.find_recipes("")), len(self.t.recipes))

    def test_cab_pairings(self):
        cabs = self.t.cab_for("Cali Rectifire")
        self.assertIn("4x12 Brit V30", cabs)
        self.assertEqual(self.t.cab_for("Nonexistent Amp"), [])

    def test_adjustments_exact_and_fuzzy(self):
        exact = self.t.adjustments_for("brighter")
        self.assertEqual(exact["goal"], "brighter")
        fuzzy = self.t.adjustments_for("make it brighter please")
        self.assertEqual(fuzzy["goal"], "brighter")
        self.assertEqual(self.t.adjustments_for("muddy")["goal"], "less muddy")
        self.assertEqual(self.t.adjustments_for("slapback delay")["goal"], "more slapback")
        self.assertEqual(self.t.adjustments_for("make it less fizzy please")["goal"], "less fizzy")
        self.assertIsNone(self.t.adjustments_for("more"))
        self.assertIsNone(self.t.adjustments_for("zorp"))

    def test_recipe_models_and_params_resolve_against_catalog(self):
        # Guards the hand-authored recipes from drifting out of sync with the
        # catalog (typo'd model or param names would otherwise fail silently
        # only when a user tries to build the chain).
        cat = ModelCatalog.load()
        bad_models, bad_params = [], []
        for r in self.t.recipes:
            for step in r.get("chain", []):
                m = cat.get_model(step["model"])
                if m is None:
                    bad_models.append((r["name"], step["model"]))
                    continue
                for pname in (step.get("key_params") or {}):
                    if m.get_param(pname) is None:
                        bad_params.append((r["name"], m.name, pname))
        for amp, cabs in self.t.pairings.items():
            if cat.get_model(amp) is None:
                bad_models.append(("pairing", amp))
            for cab in cabs:
                if cat.get_model(cab) is None:
                    bad_models.append(("pairing-cab", cab))
        self.assertEqual(bad_models, [], f"unknown models: {bad_models}")
        self.assertEqual(bad_params, [], f"unknown params: {bad_params}")

    def test_missing_file_is_tolerated(self):
        empty = ToneKnowledge.load("/no/such/tone_knowledge.json")
        self.assertEqual(empty.recipes, [])
        self.assertIsNone(empty.adjustments_for("brighter"))
        self.assertEqual(empty.find_recipes("metal"), [])


if __name__ == "__main__":
    unittest.main()
