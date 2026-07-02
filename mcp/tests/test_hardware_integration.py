"""Live hardware integration tests against a real Helix Stadium.

These are OPT-IN and skipped by default so the normal test run never touches a
device. Enable by setting ``HELIX_HW_TEST=1`` and pointing ``HELIX_HOST`` at the
unit (e.g. ``helix.local``); ``HELIX_HW_TEST`` may itself be the hostname.

All tests are NON-DESTRUCTIVE: they edit only the live edit buffer, capture each
target's original value first, and restore it via ``addCleanup``. Nothing is ever
saved, so the stored preset is untouched. Whatever preset is loaded is used as-is;
a test self-skips if the patch lacks a parameter of the type it needs.

Primary purpose: guard the regression where boolean ('b'-type) block params were
sent as an OSC integer and silently ignored by the firmware (see
``test_session.test_set_param_value_bool_uses_boolean_payload`` for the unit-level
check). This proves the write actually reaches hardware. Also guards the harness-
param-write bug, where a harness-flagged param (e.g. Sidechain) was misdirected
through the numbered-param path instead of the dedicated harness verb -- see
``test_server_tools.TestSetParamHarness`` for the unit-level check.
"""

import os
import unittest

from helix_mcp.catalog import ModelCatalog
from helix_mcp.connection import ConnectionManager, NotConnectedError
from helix_mcp.tools import HelixTools

_HW = os.environ.get("HELIX_HW_TEST")
_HOST = os.environ.get("HELIX_HOST") or (
    _HW if _HW and _HW.lower() not in ("1", "true", "yes", "on") else None
)


@unittest.skipUnless(_HW, "live device test; set HELIX_HW_TEST=1 and HELIX_HOST to run")
class TestHardwareIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not _HOST:
            raise unittest.SkipTest("HELIX_HOST (device hostname/IP) is not set")
        cls.catalog = ModelCatalog.load()
        cls.tools = HelixTools(cls.catalog, ConnectionManager(host=_HOST))
        try:
            patch = cls.tools.get_current_patch(max_params=64)
        except NotConnectedError as exc:
            raise unittest.SkipTest(f"device not reachable at {_HOST}: {exc}") from exc
        if not patch.get("ok"):
            raise unittest.SkipTest(f"could not read patch: {patch.get('error')}")
        cls.patch = patch

    # -- helpers --------------------------------------------------------------

    def _signal_blocks(self):
        for path in self.patch["paths"]:
            for blk in path["blocks"]:
                if blk.get("role") == "block" and blk.get("params"):
                    yield path["path"], blk

    def _find_param(self, predicate):
        """Return (path, position, param_name, current_display, model_id) for the
        first live block param whose catalog definition satisfies ``predicate``."""
        for path_no, blk in self._signal_blocks():
            model = self.catalog.get_model(blk["model_id"])
            if model is None:
                continue
            live = {p["name"]: p["value"] for p in blk["params"]}
            for pdef in model.params:
                if pdef.name in live and predicate(pdef):
                    return path_no, blk["position"], pdef.name, live[pdef.name], blk["model_id"]
        return None

    def _read_param(self, path_no, position, name):
        patch = self.tools.get_current_patch(max_params=64)
        for path in patch["paths"]:
            if path["path"] != path_no:
                continue
            for blk in path["blocks"]:
                if blk.get("position") == position:
                    for p in blk.get("params", []):
                        if p["name"] == name:
                            return p["value"]
        self.fail(f"param {name!r} not found at path {path_no} pos {position}")

    def _set(self, path_no, position, name, value):
        res = self.tools.set_param(path_no, position, name, value)
        self.assertTrue(res.get("ok"), f"set_param failed: {res}")
        return res

    # -- tests ----------------------------------------------------------------

    def test_bool_param_write_reaches_hardware(self):
        # Bool params carry two labels (Off/On, or e.g. Linear/Logarithmic), so
        # is_enum is True for them; match on type and derive the opposite label.
        found = self._find_param(lambda p: p.type == "b" and len(p.valid_values or []) == 2)
        if not found:
            self.skipTest("loaded patch has no boolean block param to exercise")
        path_no, pos, name, original, model_id = found
        labels = self.catalog.get_model(model_id).get_param(name).valid_values
        opposite = next(lbl for lbl in labels if lbl != original)
        self.addCleanup(self._set, path_no, pos, name, original)

        self._set(path_no, pos, name, opposite)
        # The regression: an int-encoded bool was silently dropped, so this would
        # still read the original. With the T/F typetag fix it actually flips.
        self.assertEqual(self._read_param(path_no, pos, name), opposite)

    def test_float_param_write_roundtrips(self):
        found = self._find_param(
            lambda p: p.type == "f"
            and not p.is_enum
            and p.disp_min == 0
            and p.disp_max == 10
        )
        if not found:
            self.skipTest("loaded patch has no 0-10 float block param to exercise")
        path_no, pos, name, original, _ = found
        target = 3.0 if float(original) >= 5 else 7.0
        self.addCleanup(self._set, path_no, pos, name, original)

        self._set(path_no, pos, name, target)
        self.assertAlmostEqual(float(self._read_param(path_no, pos, name)), target, delta=0.2)

    def test_enum_param_write_roundtrips(self):
        found = self._find_param(
            lambda p: p.type == "i" and p.is_enum and len(p.valid_values or []) >= 2
        )
        if not found:
            self.skipTest("loaded patch has no enum block param to exercise")
        path_no, pos, name, original, model_id = found
        labels = self.catalog.get_model(model_id).get_param(name).valid_values
        target = next(lbl for lbl in labels if lbl != original)
        self.addCleanup(self._set, path_no, pos, name, original)

        self._set(path_no, pos, name, target)
        self.assertEqual(self._read_param(path_no, pos, name), target)

    def test_harness_param_write_reaches_hardware(self):
        # Regression for the harness-param-write bug: a harness-flagged param
        # (e.g. a dynamics block's Sidechain) must go out via the dedicated
        # /HarnessParamValueSet verb. Its catalog id is drawn from a separate id
        # space and routinely collides with a real numbered param's id on the
        # same model, so writing it through the numbered-param path silently
        # misses the field (or worse, hits the colliding param instead) — see
        # docs/TECHNICAL_DETAILS.md -> "Harness parameter writes".
        found = self._find_param(lambda p: p.harness and p.is_enum and len(p.valid_values or []) >= 2)
        if not found:
            self.skipTest("loaded patch has no harness block param to exercise")
        path_no, pos, name, original, model_id = found
        labels = self.catalog.get_model(model_id).get_harness_param(name).valid_values
        target = next(lbl for lbl in labels if lbl != original)
        self.addCleanup(self._set, path_no, pos, name, original)

        self._set(path_no, pos, name, target)
        self.assertEqual(self._read_param(path_no, pos, name), target)

    def test_checkpoint_restore_roundtrips(self):
        """checkpoint -> edit a param -> restore must replay the captured signal
        chain and bring the param back to its baseline value."""
        found = self._find_param(
            lambda p: p.type == "f" and not p.is_enum and p.disp_min == 0 and p.disp_max == 10
        )
        if not found:
            self.skipTest("loaded patch has no 0-10 float block param to exercise")
        path_no, pos, name, original, _ = found

        cp = self.tools.checkpoint("hw-test")
        self.assertTrue(cp.get("ok"), cp)
        # If restore can't bring us back, fall back to reloading the preset so the
        # device is never left dirty by a failed test.
        self.addCleanup(self._set, path_no, pos, name, original)

        target = 3.0 if float(original) >= 5 else 7.0
        self._set(path_no, pos, name, target)
        self.assertAlmostEqual(float(self._read_param(path_no, pos, name)), target, delta=0.2)

        res = self.tools.restore(confirm=True)
        self.assertTrue(res.get("ok"), res)
        self.assertTrue(res.get("verified"), res)
        self.assertAlmostEqual(float(self._read_param(path_no, pos, name)), float(original), delta=0.2)


if __name__ == "__main__":
    unittest.main()
