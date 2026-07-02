"""Curated tone-design knowledge: genre/artist recipes and tweak guidance.

The model catalog (``catalog.py``) describes *what every knob does*; this module
adds the *how to make tones* layer the catalog can't: starting-point chains for
common styles, amp->cab pairings, and a semantic map from goals like "brighter"
or "tighter" to concrete parameter moves.

It is hand-authored data (``data/tone_knowledge.json``) loaded into a small
lookup, so the LLM can pull a starting point in one call instead of rediscovering
it by search + trial-and-error. Mirrors ``ModelCatalog``: a ``load()`` classmethod
that tolerates a missing/malformed file (returns an empty, still-usable instance).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .catalog import normalize_query

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TONE_DATA = Path(__file__).resolve().parent / "data" / "tone_knowledge.json"
_GOAL_STOPWORDS = {"a", "an", "bit", "it", "make", "more", "less", "please", "sound", "the", "tone"}


def _goal_terms(value: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", str(value).lower())
        if token not in _GOAL_STOPWORDS
    }


class ToneKnowledge:
    def __init__(self, data: dict | None = None):
        data = data or {}
        self.chain_conventions: str = str(data.get("chain_conventions", ""))
        self.recipes: list[dict] = [r for r in data.get("recipes", []) if isinstance(r, dict)]
        self.pairings: dict = data.get("pairings", {}) if isinstance(data.get("pairings"), dict) else {}
        self.adjustments: dict = (
            data.get("adjustments", {}) if isinstance(data.get("adjustments"), dict) else {}
        )

    @classmethod
    def load(cls, path: str | Path | None = None) -> ToneKnowledge:
        p = Path(path) if path else DEFAULT_TONE_DATA
        if not p.is_file():
            return cls({})
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls({})
        return cls(data if isinstance(data, dict) else {})

    # -- recipes --------------------------------------------------------------

    def find_recipes(self, query: str = "") -> list[dict]:
        """Recipes whose name or tags match ``query`` (all of them if empty)."""
        if not query:
            return list(self.recipes)
        needle = normalize_query(query)
        out = []
        for r in self.recipes:
            haystack = [r.get("name", ""), *r.get("tags", [])]
            if any(needle in normalize_query(h) for h in haystack):
                out.append(r)
        return out

    def cab_for(self, model: str) -> list[str]:
        """Recommended cab(s) for an amp, by name (empty if none known)."""
        if not model:
            return []
        needle = normalize_query(model)
        for amp, cabs in self.pairings.items():
            if normalize_query(amp) == needle:
                return list(cabs)
        return []

    # -- adjustments ----------------------------------------------------------

    def adjustments_for(self, goal: str) -> dict | None:
        """Param-move guidance for a semantic goal like "brighter"/"tighter".

        Matches exact key first, then substring either way, so "make it brighter"
        or "bright" both resolve to the "brighter" entry. Returns ``None`` if no
        entry matches, with the available goals available via :meth:`adjustment_goals`.
        """
        if not goal or not self.adjustments:
            return None
        needle = normalize_query(goal)
        if goal in self.adjustments:
            return {"goal": goal, "moves": self.adjustments[goal]}
        terms = _goal_terms(goal)
        for key, moves in self.adjustments.items():
            nk = normalize_query(key)
            if nk == needle or (terms and (nk in needle or needle in nk)):
                return {"goal": key, "moves": moves}
            if terms and terms & _goal_terms(key):
                return {"goal": key, "moves": moves}
        return None

    def adjustment_goals(self) -> list[str]:
        return sorted(self.adjustments.keys())
