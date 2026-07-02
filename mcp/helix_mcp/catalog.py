"""Parse the checked-in Helix Stadium model knowledge into a lookup catalog.

The structured ``generated/helix-models/*.json`` files carry human-readable
parameter ranges but **no wire IDs**. The only assets that bridge human names
to the numeric model/parameter IDs the device protocol needs are the
``generated/helix-gpt-knowledge/upload-ready/*.md`` files. This module parses
those Markdown files into an in-memory catalog so the MCP server can translate
"set the 2204 Mod amp Drive to 5" into the right ``set_model`` / ``set_param``
wire calls -- with no dependency on the proprietary Helix desktop app.

Each model section looks like::

    ## 2204 Mod
    - Model key: `HD2_AmpLine62204Mod`
    - Model ID: `628`
    - Type: Amp
    - Category: `amp`
    - Class: Guitar
    - DSP usage estimate: 11.2
    - Based on: Line 6 Original
    - Agoura model: No

    ### Parameters
    - `Drive` (`key: Drive`, `id: 1`, `type: f`): display range `0` to `10` unitless; default `3.3`. Raw range `0` to `1`; raw default `0.33`. Controls ...
    - `Mic` (`key: Mic`, `id: 1`, `type: i`): valid values `57 Dynamic`, ...; default `67 Cond`. Raw range `0` to `11`; raw default `11`. Selects ...
    - `Polarity` (`key: Polarity`, `id: 13`, `type: b`): valid values `Normal`, `Inverted`; default `Normal`. Raw range `Off` to `On`; raw default `Off`. Inverts ...
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# Default location of the knowledge files, relative to the repository root
# (this file lives at <repo>/mcp/helix_mcp/catalog.py).
_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_KNOWLEDGE_DIR = _REPO_ROOT / "generated" / "helix-gpt-knowledge" / "upload-ready"
# Input/output "models" (physical jacks, USB, path sends) are not in the markdown
# knowledge files but the device addresses them by model id just like any block.
# This map carries their ids + friendly names so the MCP can read and set them.
DEFAULT_MODEL_ID_MAP = _REPO_ROOT / "generated" / "helix-models" / "model_id_map.json"
IO_CATEGORIES = ("input", "output")
# The markdown knowledge files carry a param's wire id but not whether it lives in
# the on-device "harness" structure (e.g. a dynamics block's Sidechain) rather than
# the block's ordinary numbered-param table -- that distinction only survives in the
# generated JSON. A harness param's id is drawn from a separate id space and often
# collides with a real numbered param's id on the same model, so callers must know
# which table to address. This file is used to backfill ``ModelParam.harness``.
DEFAULT_ALL_MODELS_JSON = _REPO_ROOT / "generated" / "helix-models" / "all_models.json"


def normalize_query(value: str) -> str:
    """Lowercase and strip non-alphanumerics, matching scripts/helix_control.py."""
    return re.sub(r"[^a-z0-9]+", "", str(value).lower())


# --- regexes -----------------------------------------------------------------

_MODEL_HEADER_RE = re.compile(r"^##\s+(?P<name>.+?)\s*$")
_FIELD_RES = {
    "key": re.compile(r"^-\s*Model key:\s*`(?P<v>[^`]+)`"),
    "id": re.compile(r"^-\s*Model ID:\s*`(?P<v>\d+)`"),
    "type": re.compile(r"^-\s*Type:\s*(?P<v>.+?)\s*$"),
    "category": re.compile(r"^-\s*Category:\s*`(?P<v>[^`]+)`"),
    "cls": re.compile(r"^-\s*Class:\s*(?P<v>.+?)\s*$"),
    "based_on": re.compile(r"^-\s*Based on:\s*(?P<v>.+?)\s*$"),
    "dsp": re.compile(r"^-\s*DSP usage estimate:\s*(?P<v>[\d.]+)"),
}

_PARAM_HEAD_RE = re.compile(
    r"^-\s*`(?P<name>[^`]+)`\s*"
    r"\(`key:\s*(?P<key>[^`]+)`,\s*`id:\s*(?P<id>\d+)`,\s*`type:\s*(?P<type>[fib])`\):\s*"
    r"(?P<rest>.*)$"
)
_DISPLAY_RANGE_RE = re.compile(r"display range\s*`(?P<min>[^`]+)`\s*to\s*`(?P<max>[^`]+)`\s*(?P<unit>[^;]*);")
_VALID_VALUES_RE = re.compile(r"valid values\s*(?P<vals>.+?);\s*default", re.DOTALL)
_RAW_RANGE_RE = re.compile(r"Raw range\s*`(?P<min>[^`]+)`\s*to\s*`(?P<max>[^`]+)`")
_RAW_DEFAULT_RE = re.compile(r"raw default\s*`(?P<v>[^`]+)`")
_DEFAULT_RE = re.compile(r"(?<!raw )default\s*`(?P<v>[^`]+)`")
_VAL_TOKEN_RE = re.compile(r"`([^`]+)`")


def _to_number(text: str):
    """Parse a numeric token; map bool raw bounds (Off/On) to 0/1."""
    if text is None:
        return None
    t = text.strip()
    low = t.lower()
    if low in ("off", "false", "no"):
        return 0
    if low in ("on", "true", "yes"):
        return 1
    try:
        if re.fullmatch(r"[-+]?\d+", t):
            return int(t)
        return float(t)
    except ValueError:
        return None


# --- data model --------------------------------------------------------------


@dataclass
class ModelParam:
    name: str
    key: str
    id: int
    type: str  # "f", "i", or "b"
    raw_min: float | None = None
    raw_max: float | None = None
    raw_default: float | None = None
    disp_min: float | None = None
    disp_max: float | None = None
    disp_default: float | None = None
    unit: str = ""
    valid_values: list[str] | None = None
    description: str = ""
    # True for params that live in the device's separate "harness" structure
    # (e.g. a dynamics block's Sidechain) rather than the ordinary numbered-param
    # table. Harness params must be written via a dedicated protocol verb -- see
    # ``ModelCatalog._apply_harness_flags``.
    harness: bool = False

    @property
    def is_enum(self) -> bool:
        return bool(self.valid_values)

    def to_dict(self, include_raw: bool = False, include_description: bool = True) -> dict:
        d = {
            "name": self.name,
            "key": self.key,
            "id": self.id,
            "type": self.type,
        }
        if self.valid_values:
            d["valid_values"] = self.valid_values
        else:
            d["display_min"] = self.disp_min
            d["display_max"] = self.disp_max
            if self.unit:
                d["unit"] = self.unit
        d["display_default"] = self.disp_default
        if self.harness:
            d["harness"] = True
        # Raw wire values are only needed for low-level automation; the MCP tools
        # accept display values and convert internally, so omit them by default
        # to keep model lookups token-cheap.
        if include_raw:
            d["raw_min"] = self.raw_min
            d["raw_max"] = self.raw_max
            d["raw_default"] = self.raw_default
        if include_description and self.description:
            d["description"] = self.description
        return d


@dataclass
class Model:
    name: str
    id: int
    key: str
    type: str = ""
    category: str = ""
    cls: str = ""
    based_on: str = ""
    dsp: float | None = None
    params: list[ModelParam] = field(default_factory=list)

    def get_param(self, query) -> ModelParam | None:
        """Find a parameter by id, key, or (normalized) name.

        Id lookups skip harness params: a harness param's id is drawn from a
        separate id space and routinely collides with a real numbered param's id
        on the same model, so an id-based lookup (used to resolve wire values
        back to a definition) must not accidentally match the harness entry.
        Name/key lookups (used when a caller names a parameter directly, e.g.
        "Sidechain") are unaffected -- use ``get_harness_param`` to disambiguate
        an id lookup that is known to target the harness table.
        """
        if isinstance(query, int) or (isinstance(query, str) and query.isdigit()):
            pid = int(query)
            for p in self.params:
                if not p.harness and p.id == pid:
                    return p
        needle = normalize_query(query)
        for p in self.params:
            if normalize_query(p.key) == needle or normalize_query(p.name) == needle:
                return p
        return None

    def get_harness_param(self, query) -> ModelParam | None:
        """Find a harness-flagged parameter by id, key, or (normalized) name."""
        if isinstance(query, int) or (isinstance(query, str) and query.isdigit()):
            pid = int(query)
            for p in self.params:
                if p.harness and p.id == pid:
                    return p
        needle = normalize_query(query)
        for p in self.params:
            if p.harness and (normalize_query(p.key) == needle or normalize_query(p.name) == needle):
                return p
        return None

    def to_dict(
        self,
        include_params: bool = True,
        include_raw: bool = False,
        include_descriptions: bool = True,
    ) -> dict:
        d = {
            "name": self.name,
            "id": self.id,
            "key": self.key,
            "type": self.type,
            "category": self.category,
        }
        if self.cls:
            d["class"] = self.cls
        if self.based_on:
            d["based_on"] = self.based_on
        if self.dsp is not None:
            d["dsp_estimate"] = self.dsp
        if include_params:
            d["params"] = [
                p.to_dict(include_raw=include_raw, include_description=include_descriptions)
                for p in self.params
            ]
        else:
            d["param_count"] = len(self.params)
        return d


class ModelCatalog:
    """In-memory catalog of Helix Stadium models and their parameters."""

    def __init__(self, models: list[Model] | None = None):
        self.models: list[Model] = models or []
        self._by_id: dict[int, Model] = {}
        self._by_key: dict[str, Model] = {}
        self._by_norm_name: dict[str, list[Model]] = {}
        self._reindex()

    def _reindex(self) -> None:
        self._by_id.clear()
        self._by_key.clear()
        self._by_norm_name.clear()
        for m in self.models:
            self._by_id[m.id] = m
            self._by_key[m.key.lower()] = m
            self._by_norm_name.setdefault(normalize_query(m.name), []).append(m)

    # -- construction ---------------------------------------------------------

    @classmethod
    def load(
        cls,
        knowledge_dir: str | Path | None = None,
        model_id_map: str | Path | None = None,
        all_models_json: str | Path | None = None,
    ) -> ModelCatalog:
        directory = Path(knowledge_dir) if knowledge_dir else DEFAULT_KNOWLEDGE_DIR
        if not directory.is_dir():
            raise FileNotFoundError(
                f"Helix knowledge directory not found: {directory}. "
                "Expected generated/helix-gpt-knowledge/upload-ready/*.md in the repo."
            )
        models: list[Model] = []
        for md_file in sorted(directory.glob("*.md")):
            models.extend(cls._parse_file(md_file.read_text(encoding="utf-8")))
        if not models:
            raise ValueError(f"No models parsed from knowledge files in {directory}")
        cls._apply_harness_flags(models, all_models_json)
        # Merge in input/output models (by id) so I/O routing resolves by id/name.
        known = {m.id for m in models}
        for io in cls._load_io_models(model_id_map):
            if io.id not in known:
                models.append(io)
                known.add(io.id)
        return cls(models)

    @staticmethod
    def _apply_harness_flags(models: list[Model], all_models_json: str | Path | None = None) -> None:
        """Backfill ``ModelParam.harness`` from the generated JSON catalog.

        The markdown knowledge files carry a param's wire id but drop whether it
        is harness-flagged (that only survives in ``generated/helix-models/*.json``).
        Cross-reference by (normalized model name, normalized param name) -- the
        JSON has no wire ids of its own to match on instead.
        """
        path = Path(all_models_json) if all_models_json else DEFAULT_ALL_MODELS_JSON
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        harness_param_names: dict[str, set[str]] = {}
        for entries in data.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                model_name = entry.get("name")
                params = entry.get("params")
                if not isinstance(model_name, str) or not isinstance(params, list):
                    continue
                names = harness_param_names.setdefault(normalize_query(model_name), set())
                for p in params:
                    if isinstance(p, dict) and p.get("harness") and isinstance(p.get("name"), str):
                        names.add(normalize_query(p["name"]))
        for model in models:
            names = harness_param_names.get(normalize_query(model.name))
            if not names:
                continue
            for param in model.params:
                if normalize_query(param.name) in names:
                    param.harness = True

    @classmethod
    def _load_io_models(cls, model_id_map: str | Path | None = None) -> list[Model]:
        """Load input/output models from ``model_id_map.json``.

        These have no parameters (the device picks the physical source/destination),
        but they carry friendly names like "Instrument 2" / "Matrix 1/4\\", XLR,
        Phones" so the MCP can read and set a path's input source / output dest.
        A missing/unreadable file is tolerated (returns []).
        """
        path = Path(model_id_map) if model_id_map else DEFAULT_MODEL_ID_MAP
        if not path.is_file():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        out: list[Model] = []
        for entry in data.get("models", []) if isinstance(data, dict) else []:
            if not isinstance(entry, dict):
                continue
            category = str(entry.get("category") or "").lower()
            if category not in IO_CATEGORIES:
                continue
            mid = entry.get("id")
            key = entry.get("key") or ""
            if not isinstance(mid, int) or not key:
                continue
            name = entry.get("name") or key
            out.append(
                Model(name=str(name), id=mid, key=str(key), type=category.capitalize(), category=category)
            )
        return out

    @staticmethod
    def _parse_file(text: str) -> list[Model]:
        models: list[Model] = []
        current: Model | None = None
        in_params = False
        for line in text.splitlines():
            header = _MODEL_HEADER_RE.match(line)
            if header:
                current = Model(name=header.group("name").strip(), id=-1, key="")
                in_params = False
                models.append(current)
                continue
            if current is None:
                continue
            if line.strip().lower().startswith("### parameters"):
                in_params = True
                continue
            if not in_params:
                ModelCatalog._apply_header_field(current, line)
                continue
            param = ModelCatalog._parse_param_line(line)
            if param is not None:
                current.params.append(param)
        # Drop any malformed sections that never got an ID.
        return [m for m in models if m.id >= 0 and m.key]

    @staticmethod
    def _apply_header_field(model: Model, line: str) -> None:
        for attr, rx in _FIELD_RES.items():
            m = rx.match(line)
            if not m:
                continue
            value = m.group("v").strip()
            if attr == "id":
                model.id = int(value)
            elif attr == "dsp":
                try:
                    model.dsp = float(value)
                except ValueError:
                    model.dsp = None
            else:
                setattr(model, attr, value)
            return

    @staticmethod
    def _parse_param_line(line: str) -> ModelParam | None:
        head = _PARAM_HEAD_RE.match(line)
        if not head:
            return None
        rest = head.group("rest")
        param = ModelParam(
            name=head.group("name").strip(),
            key=head.group("key").strip(),
            id=int(head.group("id")),
            type=head.group("type"),
        )

        raw = _RAW_RANGE_RE.search(rest)
        if raw:
            param.raw_min = _to_number(raw.group("min"))
            param.raw_max = _to_number(raw.group("max"))
        raw_def = _RAW_DEFAULT_RE.search(rest)
        if raw_def:
            param.raw_default = _to_number(raw_def.group("v"))

        disp = _DISPLAY_RANGE_RE.search(rest)
        if disp:
            param.disp_min = _to_number(disp.group("min"))
            param.disp_max = _to_number(disp.group("max"))
            unit = disp.group("unit").strip()
            param.unit = "" if unit.lower() == "unitless" else unit
        else:
            vals = _VALID_VALUES_RE.search(rest)
            if vals:
                param.valid_values = [t.strip() for t in _VAL_TOKEN_RE.findall(vals.group("vals"))]

        default = _DEFAULT_RE.search(rest)
        if default:
            token = default.group("v")
            param.disp_default = _to_number(token) if param.valid_values is None else token

        # Description is whatever follows the last "raw default `...`." sentence.
        desc = rest
        cut = re.search(r"raw default\s*`[^`]+`\.\s*", rest)
        if cut:
            desc = rest[cut.end():]
        param.description = desc.strip()
        return param

    # -- lookup ---------------------------------------------------------------

    def get_model(self, query) -> Model | None:
        """Resolve a model by numeric id, model key, or (normalized) name."""
        if isinstance(query, int):
            return self._by_id.get(query)
        text = str(query).strip()
        if text.isdigit():
            found = self._by_id.get(int(text))
            if found:
                return found
        key_hit = self._by_key.get(text.lower())
        if key_hit:
            return key_hit
        name_hits = self._by_norm_name.get(normalize_query(text))
        if name_hits:
            return name_hits[0]
        return None

    def resolve_in_category(self, query, category: str) -> Model | None:
        """Resolve a model by id/key/name, restricted to one category.

        Used for I/O routing where friendly names collide across categories
        (e.g. both an input and an output are named "None").
        """
        cat = str(category).lower().strip()

        def ok(m: Model | None) -> Model | None:
            return m if m is not None and m.category.lower() == cat else None

        text = str(query).strip()
        if isinstance(query, int) or text.isdigit():
            return ok(self._by_id.get(int(text)))
        key_hit = ok(self._by_key.get(text.lower()))
        if key_hit:
            return key_hit
        for m in self._by_norm_name.get(normalize_query(text), []):
            if m.category.lower() == cat:
                return m
        return None

    def search(self, query: str = "", category: str | None = None, limit: int = 50) -> list[Model]:
        needle = normalize_query(query) if query else ""
        cat = category.lower().strip() if category else None
        # Score every match first, then sort, then truncate -- so a broad query
        # returns the *best* hits, not an arbitrary file-order prefix.
        scored: list[tuple[int, str, Model]] = []
        for m in self.models:
            if cat and m.category.lower() != cat and m.type.lower() != cat:
                continue
            if not needle:
                scored.append((0, normalize_query(m.name), m))
                continue
            name = normalize_query(m.name)
            key = normalize_query(m.key)
            if needle == name:
                score = 0
            elif name.startswith(needle):
                score = 1
            elif needle == key:
                score = 2
            elif needle in name or needle in key:
                score = 3
            else:
                continue
            scored.append((score, name, m))
        scored.sort(key=lambda t: (t[0], t[1]))
        return [m for _score, _name, m in scored[:limit]]

    def categories(self) -> list[str]:
        return sorted({m.category for m in self.models if m.category})

    def __len__(self) -> int:
        return len(self.models)
