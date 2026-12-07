#!/usr/bin/env python3
"""Infraestrutura compartilhada para execucao em cascata e persistencia de artefatos de teste."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
TESTS_DATA_DIR = REPO_ROOT / "data" / "tests"


def save_test_artifact(subdir: str, filename: str, payload: dict[str, Any]) -> Path:
    """Salva artefato JSON de teste em data/tests/<subdir>/<filename> sem sobrescrever."""
    target_dir = TESTS_DATA_DIR / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    out_file = target_dir / filename
    if out_file.exists():
        raise FileExistsError(
            f"Recusado sobrescrever artefato de teste existente: {out_file}"
        )
    out_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return out_file


@dataclass
class CascadeContext:
    """Estado compartilhado entre estagios da suite de testes em cascata (F1..F9)."""

    f1_result: dict[str, Any] | None = None
    f2_result: dict[str, Any] | None = None
    f3_result: dict[str, Any] | None = None
    f4_result: dict[str, Any] | None = None
    f5_result: dict[str, Any] | None = None
    f6_result: dict[str, Any] | None = None
    f7_result: dict[str, Any] | None = None
    f8_result: dict[str, Any] | None = None
    f9_result: dict[str, Any] | None = None
    artifact_paths: dict[str, Path] = field(default_factory=dict)
