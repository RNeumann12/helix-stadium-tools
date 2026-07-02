"""Preset addressing for Helix setlists.

Helix organizes each setlist as a fixed grid of banks x letters. A setlist holds
128 presets = 32 banks of 4 (A/B/C/D), so a hardware address like ``3A`` maps to
a 0-based container position::

    position = (bank - 1) * bank_size + letter_index
    "3A" -> (3-1)*4 + 0 = 8

These helpers are pure so they can be unit-tested without a device; the bank size
is configurable (default 4) in case a firmware/mode uses a different layout.
"""

from __future__ import annotations

import re

DEFAULT_BANK_SIZE = 4
# A setlist holds 128 presets; the bank count follows from the bank size.
SETLIST_CAPACITY = 128
_LETTERS = "ABCDEFGH"
_ADDR_RE = re.compile(r"^\s*(\d+)\s*([A-Ha-h])\s*$")


def address_to_position(text: str, bank_size: int = DEFAULT_BANK_SIZE) -> int | None:
    """Convert a preset address such as ``"3A"`` to a 0-based position.

    Returns ``None`` if *text* is not a valid address for *bank_size* --
    including banks beyond the 128-preset setlist capacity (e.g. "999A"),
    so impossible addresses fail early instead of resolving to a position
    no setlist can hold.
    """
    if not isinstance(text, str):
        return None
    m = _ADDR_RE.match(text)
    if not m:
        return None
    bank = int(m.group(1))
    letter_index = _LETTERS.index(m.group(2).upper())
    max_banks = SETLIST_CAPACITY // bank_size if bank_size > 0 else 0
    if bank < 1 or bank > max_banks or letter_index >= bank_size:
        return None
    return (bank - 1) * bank_size + letter_index


def position_to_address(position, bank_size: int = DEFAULT_BANK_SIZE) -> str | None:
    """Convert a 0-based position to a preset address such as ``"3A"``."""
    if not isinstance(position, int) or position < 0:
        return None
    bank = position // bank_size + 1
    letter_index = position % bank_size
    if letter_index >= len(_LETTERS):
        return None
    return f"{bank}{_LETTERS[letter_index]}"


def is_address(text, bank_size: int = DEFAULT_BANK_SIZE) -> bool:
    return address_to_position(text, bank_size) is not None
