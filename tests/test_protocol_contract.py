"""Dependency-free checks for the shared protocol contract."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from helix.editbuffer import CLEARABLE_FLOW_POSITIONS, COPYABLE_FLOW_POSITIONS
from helix.session import (
    FACTORY_PRESETS_CID,
    JOIN_MODEL_IDS,
    SETLIST_DIRECTORY_CID,
    SNAPSHOT_COLOR_NAMES,
    SPLIT_MODEL_IDS,
    USER_PRESETS_CID,
)

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "protocol" / "commands.yaml"


def _contract_text() -> str:
    return CONTRACT.read_text(encoding="utf-8")


def _top_level_block(text: str, name: str) -> str:
    match = re.search(rf"^{re.escape(name)}:\n(?P<body>.*?)(?=^[a-zA-Z_]+:|\Z)", text, re.M | re.S)
    if not match:
        raise AssertionError(f"missing top-level block {name!r}")
    return match.group("body")


def _parse_named_children(block: str) -> set[str]:
    return set(re.findall(r"^  ([a-zA-Z0-9_]+):", block, re.M))


def _parse_command_blocks(text: str, name: str = "commands") -> list[dict[str, str]]:
    body = _top_level_block(text, name)
    raw_blocks = re.split(r"(?m)^  - id:\s*", body)
    commands = []
    for raw in raw_blocks[1:]:
        lines = raw.splitlines()
        command_id = lines[0].strip()
        fields = {"id": command_id}
        current_key = None
        for line in lines[1:]:
            match = re.match(r"^    ([a-zA-Z0-9_]+):\s*(.*)$", line)
            if match:
                current_key = match.group(1)
                fields[current_key] = match.group(2).strip()
                continue
            if current_key and line.startswith("      ") and fields[current_key]:
                fields[current_key] += "\n" + line.strip()
        commands.append(fields)
    return commands


class TestProtocolContract(unittest.TestCase):
    def test_contract_has_required_sections(self):
        text = _contract_text()
        for section in ("schema_version", "status_semantics", "constants", "commands", "unresolved_commands"):
            self.assertRegex(text, rf"(?m)^{section}:", f"missing {section}")

    def test_commands_have_required_fields_and_unique_ids(self):
        commands = _parse_command_blocks(_contract_text())
        self.assertGreater(len(commands), 10)
        seen = set()
        required = {"id", "category", "address", "request_typetags", "request_args", "response", "mutates", "verified"}
        for command in commands:
            with self.subTest(command=command["id"]):
                self.assertNotIn(command["id"], seen)
                seen.add(command["id"])
                self.assertTrue(required.issubset(command), f"missing {required - set(command)}")
                self.assertRegex(command["address"], r"^/[A-Za-z0-9]+")
                self.assertTrue(command["category"])
                self.assertTrue(command["verified"])

    def test_success_references_are_defined(self):
        text = _contract_text()
        semantics = _parse_named_children(_top_level_block(text, "status_semantics"))
        commands = _parse_command_blocks(text)
        for command in commands:
            success = command.get("success")
            if success:
                with self.subTest(command=command["id"]):
                    self.assertIn(success, semantics)

    def test_contract_constants_match_python_protocol_constants(self):
        text = _contract_text()
        self.assertIn(f"factory_presets: {FACTORY_PRESETS_CID}", text)
        self.assertIn(f"user_presets: {USER_PRESETS_CID}", text)
        self.assertIn(f"setlist_directory: {SETLIST_DIRECTORY_CID}", text)
        for model_id in sorted(SPLIT_MODEL_IDS):
            self.assertRegex(text, rf"split:\s*\[[^\]]*\b{model_id}\b")
        for model_id in sorted(JOIN_MODEL_IDS):
            self.assertRegex(text, rf"join:\s*\[[^\]]*\b{model_id}\b")
        for pos in COPYABLE_FLOW_POSITIONS:
            self.assertRegex(text, rf"copyable:\n\s+\[[^\]]*\b{pos}\b", f"copyable missing {pos}")
        for pos in CLEARABLE_FLOW_POSITIONS:
            self.assertRegex(text, rf"clearable:\n\s+\[[^\]]*\b{pos}\b", f"clearable missing {pos}")
        for index, name in SNAPSHOT_COLOR_NAMES.items():
            self.assertRegex(text, rf"(?m)^\s+{index}:\s+{re.escape(name)}$")

    def test_unresolved_commands_are_not_public(self):
        unresolved = _parse_command_blocks(_contract_text(), name="unresolved_commands")
        self.assertGreaterEqual(len(unresolved), 1)
        for command in unresolved:
            with self.subTest(command=command["id"]):
                self.assertEqual(command.get("status"), "unresolved")
                self.assertIn("note", command)


if __name__ == "__main__":
    unittest.main()
