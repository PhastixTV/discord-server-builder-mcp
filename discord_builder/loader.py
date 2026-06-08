"""Blueprint and snapshot file loading."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class BlueprintLoadError(ValueError):
    """Raised when a blueprint file cannot be read or parsed."""


def load_document(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    try:
        raw = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise BlueprintLoadError(f"Cannot read {source}: {exc}") from exc

    suffix = source.suffix.lower()
    try:
        if suffix in {".yaml", ".yml"}:
            try:
                import yaml
            except ImportError as exc:
                raise BlueprintLoadError("YAML support requires PyYAML.") from exc
            data = yaml.safe_load(raw)
        else:
            data = json.loads(raw)
    except Exception as exc:
        raise BlueprintLoadError(f"Cannot parse {source}: {exc}") from exc

    if not isinstance(data, dict):
        raise BlueprintLoadError(f"{source} must contain a JSON/YAML object.")
    return data


def extract_blueprint(document: dict[str, Any]) -> dict[str, Any]:
    if "blueprint" in document and isinstance(document["blueprint"], dict):
        return document["blueprint"]
    return document


def load_blueprint(path: str | Path) -> dict[str, Any]:
    return extract_blueprint(load_document(path))


def write_json(path: str | Path, data: dict[str, Any]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target
