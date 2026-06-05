"""Display<->raw conversion tests."""

import unittest

from helix_mcp.catalog import ModelCatalog, ModelParam
from helix_mcp.conversions import ConversionError, to_display, to_raw


def float_param(**kw) -> ModelParam:
    base = dict(name="Drive", key="Drive", id=1, type="f",
                disp_min=0, disp_max=10, raw_min=0, raw_max=1, disp_default=3.3)
    base.update(kw)
    return ModelParam(**base)


def enum_param() -> ModelParam:
    return ModelParam(name="Mic", key="Mic", id=1, type="i",
                      raw_min=0, raw_max=2, valid_values=["57 Dynamic", "421 Dynamic", "67 Cond"])


def bool_param() -> ModelParam:
    return ModelParam(name="Deep", key="Deep", id=7, type="b",
                      raw_min=0, raw_max=1, valid_values=["Off", "On"])


class TestToRaw(unittest.TestCase):
    def test_float_midpoint(self):
        raw, vt = to_raw(float_param(), 5)
        self.assertAlmostEqual(raw, 0.5)
        self.assertEqual(vt, "f")

    def test_float_clamps_high_and_low(self):
        self.assertAlmostEqual(to_raw(float_param(), 99)[0], 1.0)
        self.assertAlmostEqual(to_raw(float_param(), -99)[0], 0.0)

    def test_float_string_value(self):
        self.assertAlmostEqual(to_raw(float_param(), "2.5")[0], 0.25)

    def test_float_custom_display_range(self):
        p = float_param(disp_min=-12, disp_max=12)
        self.assertAlmostEqual(to_raw(p, 0)[0], 0.5)

    def test_enum_by_label(self):
        raw, vt = to_raw(enum_param(), "67 Cond")
        self.assertEqual(raw, 2)
        self.assertEqual(vt, "i")

    def test_enum_label_normalized(self):
        self.assertEqual(to_raw(enum_param(), "67cond")[0], 2)

    def test_enum_by_index(self):
        self.assertEqual(to_raw(enum_param(), 1)[0], 1)

    def test_enum_invalid_raises(self):
        with self.assertRaises(ConversionError):
            to_raw(enum_param(), "nonexistent")

    def test_bool_true_false_tokens(self):
        self.assertEqual(to_raw(bool_param(), "on")[0], 1)
        self.assertEqual(to_raw(bool_param(), True)[0], 1)
        self.assertEqual(to_raw(bool_param(), "off")[0], 0)
        self.assertEqual(to_raw(bool_param(), False)[0], 0)
        self.assertEqual(to_raw(bool_param(), "on")[1], "b")

    def test_bool_by_label(self):
        self.assertEqual(to_raw(bool_param(), "On")[0], 1)


class TestToDisplay(unittest.TestCase):
    def test_float_roundtrip(self):
        p = float_param()
        raw, _ = to_raw(p, 7)
        self.assertAlmostEqual(to_display(p, raw), 7, places=1)

    def test_enum_index_to_label(self):
        self.assertEqual(to_display(enum_param(), 2), "67 Cond")

    def test_bool_displays_label(self):
        # Bool params carry On/Off (or Normal/Inverted) labels, which read better
        # in a patch summary than raw True/False.
        self.assertEqual(to_display(bool_param(), 1), "On")
        self.assertEqual(to_display(bool_param(), 0), "Off")

    def test_bool_without_labels_is_python_bool(self):
        from helix_mcp.catalog import ModelParam
        p = ModelParam(name="Flag", key="Flag", id=1, type="b", raw_min=0, raw_max=1)
        self.assertIs(to_display(p, 1), True)
        self.assertIs(to_display(p, 0), False)


class TestRealCatalogConversion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = ModelCatalog.load()

    def test_real_drive_param(self):
        drive = self.cat.get_model("2204 Mod").get_param("Drive")
        raw, vt = to_raw(drive, 5)
        self.assertAlmostEqual(raw, 0.5)
        self.assertEqual(vt, "f")


if __name__ == "__main__":
    unittest.main()
