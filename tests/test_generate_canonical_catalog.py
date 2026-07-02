import json
import tempfile
import unittest
from pathlib import Path

from helix_mcp.catalog import Model, ModelCatalog, ModelParam

from scripts.generate_canonical_catalog import (
    build_canonical_catalog,
    write_canonical_catalog,
)


class TestGenerateCanonicalCatalog(unittest.TestCase):
    def test_build_canonical_catalog_is_sorted_and_schema_versioned(self):
        catalog = ModelCatalog(
            [
                Model(name="Beta Delay", id=20, key="DelayBeta", type="Delay", category="delay"),
                Model(
                    name="Alpha Amp",
                    id=10,
                    key="AmpAlpha",
                    type="Amp",
                    category="amp",
                    cls="Guitar",
                    based_on="Example Amp",
                    dsp=7.5,
                    params=[
                        ModelParam(
                            name="Drive",
                            key="Drive",
                            id=2,
                            type="f",
                            raw_min=0,
                            raw_max=1,
                            raw_default=0.5,
                            disp_min=0,
                            disp_max=10,
                            disp_default=5,
                            description="Sets gain.",
                        ),
                        ModelParam(name="Bright", key="Bright", id=1, type="b", valid_values=["Off", "On"]),
                    ],
                ),
            ]
        )

        payload = build_canonical_catalog(catalog, source="test")

        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["source"], "test")
        self.assertEqual(payload["model_count"], 2)
        self.assertEqual(payload["categories"], {"amp": 1, "delay": 1})
        self.assertEqual([model["name"] for model in payload["models"]], ["Alpha Amp", "Beta Delay"])
        self.assertEqual([param["name"] for param in payload["models"][0]["params"]], ["Bright", "Drive"])
        self.assertEqual(payload["models"][0]["params"][0]["valid_values"], ["Off", "On"])
        self.assertEqual(payload["models"][0]["params"][1]["display_max"], 10)

    def test_write_canonical_catalog_is_deterministic_json(self):
        payload = {
            "schema_version": 1,
            "source": "test",
            "model_count": 0,
            "categories": {},
            "models": [],
        }
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "catalog.json"
            write_canonical_catalog(payload, output)

            text = output.read_text(encoding="utf-8")
            self.assertTrue(text.endswith("\n"))
            self.assertEqual(json.loads(text), payload)


if __name__ == "__main__":
    unittest.main()
