"""Catalog parser tests against the real checked-in knowledge markdown."""

import unittest

from helix_mcp.catalog import ModelCatalog


class TestCatalogLoad(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = ModelCatalog.load()

    def test_loads_many_models(self):
        self.assertGreater(len(self.cat), 500)

    def test_categories_present(self):
        cats = self.cat.categories()
        for expected in ("amp", "delay", "reverb", "distortion", "modulation"):
            self.assertIn(expected, cats)

    def test_known_amp_and_float_param(self):
        m = self.cat.get_model("2204 Mod")
        self.assertIsNotNone(m)
        self.assertEqual(m.id, 628)
        self.assertEqual(m.key, "HD2_AmpLine62204Mod")
        drive = m.get_param("Drive")
        self.assertIsNotNone(drive)
        self.assertEqual(drive.id, 1)
        self.assertEqual(drive.type, "f")
        self.assertEqual(drive.disp_min, 0)
        self.assertEqual(drive.disp_max, 10)
        self.assertEqual(drive.raw_min, 0)
        self.assertEqual(drive.raw_max, 1)
        self.assertAlmostEqual(drive.disp_default, 3.3)
        self.assertTrue(drive.description)

    def test_lookup_by_id_and_key(self):
        self.assertEqual(self.cat.get_model(628).name, "2204 Mod")
        self.assertEqual(self.cat.get_model("HD2_AmpLine62204Mod").id, 628)
        # numeric string also resolves to id
        self.assertEqual(self.cat.get_model("628").name, "2204 Mod")

    def test_enum_param_parses_valid_values(self):
        cab = self.cat.get_model("1x10 US Princess")
        self.assertIsNotNone(cab)
        mic = cab.get_param("Mic")
        self.assertEqual(mic.type, "i")
        self.assertTrue(mic.is_enum)
        self.assertEqual(len(mic.valid_values), 12)
        self.assertEqual(mic.raw_min, 0)
        self.assertEqual(mic.raw_max, 11)
        self.assertIn("67 Cond", mic.valid_values)

    def test_bool_param_parses(self):
        # Find any boolean parameter and check it has two states mapped 0/1.
        found = None
        for m in self.cat.models:
            for p in m.params:
                if p.type == "b":
                    found = p
                    break
            if found:
                break
        self.assertIsNotNone(found)
        self.assertEqual(found.raw_min, 0)
        self.assertEqual(found.raw_max, 1)
        self.assertEqual(len(found.valid_values or []), 2)

    def test_search_filters_by_category(self):
        amps = self.cat.search(category="amp", limit=1000)
        self.assertTrue(amps)
        self.assertTrue(all(m.category == "amp" for m in amps))

    def test_io_models_merged(self):
        # Input/output models live in model_id_map.json, not the markdown.
        cats = self.cat.categories()
        self.assertIn("input", cats)
        self.assertIn("output", cats)
        inst2 = self.cat.get_model(774)
        self.assertIsNotNone(inst2)
        self.assertEqual(inst2.name, "Instrument 2")
        self.assertEqual(inst2.category, "input")
        self.assertEqual(self.cat.get_model("Instrument 2").id, 774)

    def test_resolve_in_category_disambiguates_collisions(self):
        # Both an input and an output are named "None"; category scopes the hit.
        self.assertEqual(self.cat.resolve_in_category("None", "input").id, 771)
        self.assertEqual(self.cat.resolve_in_category("None", "output").id, 789)
        # Cross-category lookups must not leak.
        self.assertIsNone(self.cat.resolve_in_category("Instrument 2", "output"))
        self.assertIsNone(self.cat.resolve_in_category("2204 Mod", "input"))

    def test_io_models_have_no_params(self):
        self.assertEqual(self.cat.get_model(779).params, [])

    def test_dsp_estimate_parsed(self):
        m = self.cat.get_model("2204 Mod")
        self.assertAlmostEqual(m.dsp, 11.2)
        self.assertEqual(m.to_dict()["dsp_estimate"], 11.2)

    def test_get_model_omits_raw_by_default(self):
        d = self.cat.get_model("2204 Mod").to_dict()
        first = d["params"][0]
        self.assertNotIn("raw_min", first)
        self.assertNotIn("raw_max", first)
        self.assertNotIn("raw_default", first)
        self.assertIn("display_min", first)

    def test_get_model_raw_and_description_flags(self):
        m = self.cat.get_model("2204 Mod")
        d = m.to_dict(include_raw=True, include_descriptions=False)
        first = d["params"][0]
        self.assertIn("raw_min", first)
        self.assertNotIn("description", first)

    def test_search_ranks_exact_before_substring(self):
        # "Noise Gate" must rank ahead of models that merely contain "gate".
        hits = self.cat.search("Noise Gate", limit=5)
        self.assertEqual(hits[0].name, "Noise Gate")

    def test_search_does_not_drop_better_hit_to_truncation(self):
        # An exact-name hit must survive a tiny limit even if it sorts late in
        # file order (ranking happens before truncation).
        hits = self.cat.search("2204 Mod", limit=1)
        self.assertEqual(hits[0].name, "2204 Mod")


if __name__ == "__main__":
    unittest.main()
