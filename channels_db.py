"""
channels_db.py
==============
Manages the persistent JSON database of blocked YouTube channels.

File layout (channels.json):
{
  "channels": [
    {
      "name": "xNestorio Movies",
      "reason": "minecraft",
      "added": "2026-05-03T12:00:00"
    },
    ...
  ]
}
"""

import json
import os
from datetime import datetime, timezone

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "channels.json")


# ── Internal helpers ──────────────────────────────────────────────────────────

def _load() -> dict:
    if not os.path.exists(DB_PATH):
        return {"channels": []}
    with open(DB_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(data: dict) -> None:
    with open(DB_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ── Public API ────────────────────────────────────────────────────────────────

def list_channels() -> list[dict]:
    """Return all saved channel records."""
    return _load()["channels"]


def is_known(channel_name: str) -> bool:
    """Return True if channel_name is already in the database (case-insensitive)."""
    if not channel_name:
        return False
    lower = channel_name.lower()
    return any(c["name"].lower() == lower for c in _load()["channels"])


def add_channel(channel_name: str, reason: str = "") -> bool:
    """
    Add a channel to the database.
    Returns True if added, False if it was already present.
    """
    if not channel_name:
        return False
    data = _load()
    lower = channel_name.lower()
    if any(c["name"].lower() == lower for c in data["channels"]):
        return False  # already exists
    data["channels"].append({
        "name": channel_name,
        "reason": reason,
        "added": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
    })
    data["channels"].sort(key=lambda c: c["name"].lower())
    _save(data)
    return True


def remove_channel(channel_name: str) -> bool:
    """
    Remove a channel from the database by name (case-insensitive).
    Returns True if removed, False if not found.
    """
    data = _load()
    lower = channel_name.lower()
    before = len(data["channels"])
    data["channels"] = [c for c in data["channels"] if c["name"].lower() != lower]
    if len(data["channels"]) == before:
        return False
    _save(data)
    return True


def known_names_lower() -> set[str]:
    """Return a set of all saved channel names in lowercase (fast lookup)."""
    return {c["name"].lower() for c in _load()["channels"]}
