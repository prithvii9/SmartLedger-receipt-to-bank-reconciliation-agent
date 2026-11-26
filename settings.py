"""Load config.yaml once and hand out plain dicts.

Run on its own to print the effective configuration:
    python settings.py
"""
from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.yaml"


@lru_cache(maxsize=4)
def _read(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Return a fresh deep copy so callers can mutate it safely."""
    return copy.deepcopy(_read(str(path or CONFIG_PATH)))


if __name__ == "__main__":
    print(json.dumps(load_config(), indent=2))
