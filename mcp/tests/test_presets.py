"""Pure preset-addressing tests."""

import unittest

from helix_mcp import presets


class TestAddressing(unittest.TestCase):
    def test_address_to_position_default_bank4(self):
        self.assertEqual(presets.address_to_position("1A"), 0)
        self.assertEqual(presets.address_to_position("1D"), 3)
        self.assertEqual(presets.address_to_position("2A"), 4)
        self.assertEqual(presets.address_to_position("3A"), 8)
        self.assertEqual(presets.address_to_position("3B"), 9)

    def test_case_and_whitespace_insensitive(self):
        self.assertEqual(presets.address_to_position(" 3a "), 8)

    def test_position_to_address_roundtrip(self):
        for pos in range(0, 40):
            addr = presets.position_to_address(pos)
            self.assertEqual(presets.address_to_position(addr), pos)

    def test_letter_out_of_range_for_bank_size(self):
        # With bank size 4, only A-D are valid.
        self.assertIsNone(presets.address_to_position("1E"))
        self.assertEqual(presets.address_to_position("1E", bank_size=8), 4)

    def test_invalid_inputs(self):
        for bad in ["", "A", "3", "foo", "A3", None, 7]:
            self.assertIsNone(presets.address_to_position(bad))

    def test_is_address(self):
        self.assertTrue(presets.is_address("3A"))
        self.assertFalse(presets.is_address("Last Resort"))
        self.assertFalse(presets.is_address("495"))

    def test_custom_bank_size(self):
        self.assertEqual(presets.address_to_position("3A", bank_size=8), 16)
        self.assertEqual(presets.position_to_address(16, bank_size=8), "3A")

    def test_bank_beyond_setlist_capacity_is_invalid(self):
        # 128 presets / bank size 4 = banks 1-32.
        self.assertEqual(presets.address_to_position("32D"), 127)
        self.assertIsNone(presets.address_to_position("33A"))
        self.assertIsNone(presets.address_to_position("999A"))
        self.assertFalse(presets.is_address("999A"))
        # With bank size 8 the capacity allows only 16 banks.
        self.assertIsNone(presets.address_to_position("17A", bank_size=8))


if __name__ == "__main__":
    unittest.main()
