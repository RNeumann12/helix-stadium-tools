#!/usr/bin/env python3
"""Generate a schema-versioned canonical model catalog JSON file.

This is the first step toward making structured data the source of truth for
MCP, mobile, and generated Markdown. Today it still reads through
``ModelCatalog`` (which parses the generated knowledge Markdown), but the output
shape is deterministic and suitable for validation/generation work.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "mcp"))

from helix_mcp.catalog import Model, ModelCatalog, ModelParam  # noqa: E402

SCHEMA_VERSION = 1
DEFAULT_OUTPUT = ROOT / "generated" / "helix-catalog" / "catalog.json"


def _param_to_canonical(param: ModelParam) -> dict:
    data = {
        "id": param.id,
        "key": param.key,
        "name": param.name,
        "type": param.type,
        "raw_min": param.raw_min,
        "raw_max": param.raw_max,
        "raw_default": param.raw_default,
        "display_min": param.disp_min,
        "display_max": param.disp_max,
        "display_default": param.disp_default,
        "unit": param.unit or None,
        "valid_values": list(param.valid_values) if param.valid_values else None,
        "description": param.description or None,
    }
    return {key: value for key, value in data.items() if value is not None}


def _model_to_canonical(model: Model) -> dict:
    data = {
        "id": model.id,
        "key": model.key,
        "name": model.name,
        "type": model.type,
        "category": model.category,
        "class": model.cls or None,
        "based_on": model.based_on or None,
        "dsp_estimate": model.dsp,
        "params": [_param_to_canonical(param) for param in sorted(model.params, key=lambda p: (p.id, p.key))],
    }
    return {key: value for key, value in data.items() if value is not None}


def build_canonical_catalog(catalog: ModelCatalog, source: str = "generated/helix-gpt-knowledge/upload-ready") -> dict:
    """Return a deterministic canonical catalog payload."""
    models = sorted(catalog.models, key=lambda model: (model.category, model.name.lower(), model.id))
    categories = {}
    for model in models:
        categories[model.category] = categories.get(model.category, 0) + 1
    return {
        "schema_version": SCHEMA_VERSION,
        "source": source,
        "model_count": len(models),
        "categories": dict(sorted(categories.items())),
        "models": [_model_to_canonical(model) for model in models],
    }


def write_canonical_catalog(payload: dict, output: str | Path) -> Path:
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    output_path.write_text(text, encoding="utf-8")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()

    catalog = ModelCatalog.load()
    payload = build_canonical_catalog(catalog)
    output = write_canonical_catalog(payload, args.output)
    print(f"Wrote {output} ({payload['model_count']} models)")


if __name__ == "__main__":
    main()
