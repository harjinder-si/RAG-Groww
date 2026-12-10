"""Write data/structured/source_registry.json. Does not fetch or embed pages."""

from __future__ import annotations

import json

from src.common.config import get_settings
from src.ingestion.schemes import build_source_registry


def write_source_registry() -> None:
    registry = build_source_registry()
    destination = get_settings().structured_dir / "source_registry.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = registry.model_dump(mode="json")
    destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    write_source_registry()
