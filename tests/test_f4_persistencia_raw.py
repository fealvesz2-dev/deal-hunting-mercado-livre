#!/usr/bin/env python3
"""Teste da Feature 4: Persistencia imutavel de snapshots brutos em data/raw/."""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import sys
import unittest
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT_LOCAL = TESTS_DIR.parent
SCRIPTS_DIR = REPO_ROOT_LOCAL / "scripts"

for path_item in (TESTS_DIR, SCRIPTS_DIR):
    if str(path_item) not in sys.path:
        sys.path.insert(0, str(path_item))

from cascade_context import REPO_ROOT, TESTS_DATA_DIR, save_test_artifact  # noqa: E402
from collect_ofertas import save_raw_snapshot  # noqa: E402
from process_ofertas import load_raw_snapshot  # noqa: E402
from test_ofertas_navegacao import discover_latest_batch  # noqa: E402

RAW_FILENAME_REGEX = re.compile(
    r"^ofertas_ml_\d{4}-\d{2}-\d{2}_\d{4}_p(\d{2,})\.json$"
)


def _sha256_file(path: Path) -> str:
    """Calcula SHA-256 hexadecimal do arquivo."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_f4_raw_persistence(
    existing_snapshots: list[tuple[str, dict[str, Any]]] | None = None,
    save_raw_used: bool = False,
) -> dict[str, Any]:
    """Valida nomenclatura, integridade JSON e imutabilidade dos snapshots brutos."""
    stamp_artifact = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    stamp_raw = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
    probe_dir = TESTS_DATA_DIR / "f4" / f"raw_probe_{stamp_artifact}"

    files_validated: list[dict[str, Any]] = []
    probe_first_file: Path | None = None
    first_page = 1

    if existing_snapshots is None:
        source = "offline_latest_raw_batch"
        batch_paths = discover_latest_batch()
        snapshots = [(p.name, load_raw_snapshot(p)) for p in batch_paths]
        snapshots.sort(key=lambda item: int(item[1].get("meta", {}).get("pagina", 0)))

        for orig_label, snap in snapshots:
            page_num = int(snap.get("meta", {}).get("pagina", 0))
            out_file = save_raw_snapshot(snap, probe_dir, stamp_raw, page_num)
            if probe_first_file is None:
                probe_first_file = out_file
                first_page = page_num
            reloaded = load_raw_snapshot(out_file)
            files_validated.append(
                {
                    "filename": out_file.name,
                    "path": str(out_file),
                    "pagina": page_num,
                    "size_bytes": out_file.stat().st_size,
                    "cards_expected": len(snap.get("cards", [])),
                    "cards_reloaded": len(reloaded.get("cards", [])),
                    "meta_present": isinstance(reloaded.get("meta"), dict),
                    "sha256": _sha256_file(out_file),
                    "orig_label": orig_label,
                }
            )
    elif save_raw_used:
        source = "cascade_from_f3_saved_raw"
        ordered = sorted(
            existing_snapshots,
            key=lambda item: int(item[1].get("meta", {}).get("pagina", 0)),
        )
        for label, snap in ordered:
            page_num = int(snap.get("meta", {}).get("pagina", 0))
            real_file = REPO_ROOT / "data" / "raw" / label
            reloaded = load_raw_snapshot(real_file)
            files_validated.append(
                {
                    "filename": real_file.name,
                    "path": str(real_file),
                    "pagina": page_num,
                    "size_bytes": real_file.stat().st_size,
                    "cards_expected": len(snap.get("cards", [])),
                    "cards_reloaded": len(reloaded.get("cards", [])),
                    "meta_present": isinstance(reloaded.get("meta"), dict),
                    "sha256": _sha256_file(real_file),
                    "orig_label": label,
                }
            )

        first_snap = ordered[0][1]
        first_page = int(first_snap.get("meta", {}).get("pagina", 1))
        probe_first_file = save_raw_snapshot(first_snap, probe_dir, stamp_raw, first_page)
    else:
        source = "cascade_from_f3_in_memory"
        ordered = sorted(
            existing_snapshots,
            key=lambda item: int(item[1].get("meta", {}).get("pagina", 0)),
        )
        for orig_label, snap in ordered:
            page_num = int(snap.get("meta", {}).get("pagina", 0))
            out_file = save_raw_snapshot(snap, probe_dir, stamp_raw, page_num)
            if probe_first_file is None:
                probe_first_file = out_file
                first_page = page_num
            reloaded = load_raw_snapshot(out_file)
            files_validated.append(
                {
                    "filename": out_file.name,
                    "path": str(out_file),
                    "pagina": page_num,
                    "size_bytes": out_file.stat().st_size,
                    "cards_expected": len(snap.get("cards", [])),
                    "cards_reloaded": len(reloaded.get("cards", [])),
                    "meta_present": isinstance(reloaded.get("meta"), dict),
                    "sha256": _sha256_file(out_file),
                    "orig_label": orig_label,
                }
            )

    if probe_first_file is None:
        raise ValueError("Nenhum snapshot disponivel para validar persistencia na Feature 4.")

    hash_before = _sha256_file(probe_first_file)
    overwrite_blocked = False
    overwrite_error = ""
    try:
        save_raw_snapshot(
            {"meta": {"pagina": first_page, "probe": "mutated"}, "cards": []},
            probe_dir,
            stamp_raw,
            first_page,
        )
    except FileExistsError as exc:
        overwrite_blocked = True
        overwrite_error = str(exc)

    hash_after = _sha256_file(probe_first_file)
    sha256_preserved = hash_before == hash_after

    executed_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    payload: dict[str, Any] = {
        "feature": "F4_persistencia_imutavel_raw",
        "executed_at": executed_at,
        "source": source,
        "save_raw_used": save_raw_used,
        "probe_dir": str(probe_dir),
        "files_count": len(files_validated),
        "files_validated": files_validated,
        "immutability": {
            "target_file": str(probe_first_file),
            "overwrite_blocked": overwrite_blocked,
            "overwrite_error": overwrite_error,
            "sha256_before": hash_before,
            "sha256_after": hash_after,
            "sha256_preserved": sha256_preserved,
        },
    }

    artifact_path = save_test_artifact(
        "f4", f"f4_persistencia_raw_{stamp_artifact}.json", payload
    )

    return {
        "payload": payload,
        "artifact_path": artifact_path,
    }


class TestF4PersistenciaRaw(unittest.TestCase):
    """Valida nomenclatura, integridade JSON e imutabilidade dos snapshots em data/raw/."""

    LIVE_F4_RESULT: dict[str, Any] | None = None
    f4_result: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if cls.LIVE_F4_RESULT is not None:
            cls.f4_result = cls.LIVE_F4_RESULT
        else:
            cls.f4_result = run_f4_raw_persistence()

    def test_01_nomenclatura_e_sequencia_arquivos_raw(self) -> None:
        """Valida padrao ofertas_ml_YYYY-MM-DD_HHMM_pXX.json e sequencia continua 1..N."""
        payload = self.f4_result["payload"]
        files = payload.get("files_validated", [])
        self.assertGreaterEqual(int(payload.get("files_count", 0)), 1)
        self.assertEqual(len(files), int(payload["files_count"]))

        paginas: list[int] = []
        for item in files:
            filename = str(item.get("filename") or "")
            match = RAW_FILENAME_REGEX.match(filename)
            self.assertIsNotNone(
                match,
                f"Nome fora do padrao ofertas_ml_YYYY-MM-DD_HHMM_pXX.json: {filename}",
            )
            assert match is not None
            suffix_page = int(match.group(1))
            pagina = int(item.get("pagina", 0))
            self.assertEqual(
                suffix_page,
                pagina,
                f"Sufixo _p{suffix_page:02d} diverge de meta.pagina={pagina} em {filename}",
            )
            paginas.append(pagina)

        self.assertEqual(
            paginas,
            list(range(1, len(files) + 1)),
            f"Paginas fora de sequencia na F4: {paginas}",
        )

    def test_02_integridade_json_e_leitura_raw(self) -> None:
        """Valida existencia em disco, tamanho > 0, meta/cards e leitura via load_raw_snapshot."""
        files = self.f4_result["payload"].get("files_validated", [])
        self.assertGreater(len(files), 0)

        for item in files:
            file_path = Path(str(item["path"]))
            self.assertTrue(file_path.exists(), f"Arquivo raw nao encontrado: {file_path}")
            self.assertGreater(int(item.get("size_bytes", 0)), 0)
            self.assertTrue(item.get("meta_present"), f"meta ausente em {file_path.name}")
            expected = int(item.get("cards_expected", 0))
            reloaded = int(item.get("cards_reloaded", 0))
            self.assertGreater(expected, 0, f"Zero cards esperados em {file_path.name}")
            self.assertEqual(
                reloaded,
                expected,
                f"Divergencia cards recarregados vs esperados em {file_path.name}",
            )

        first_loaded = load_raw_snapshot(Path(str(files[0]["path"])))
        self.assertIn("meta", first_loaded)
        self.assertIn("cards", first_loaded)

    def test_03_imutabilidade_e_recusa_sobrescrita(self) -> None:
        """Confirma que tentar sobrescrever snapshot existente dispara FileExistsError e preserva SHA-256."""
        imm = self.f4_result["payload"].get("immutability", {})
        self.assertIs(
            imm.get("overwrite_blocked"),
            True,
            "save_raw_snapshot permitiu sobrescrever arquivo existente.",
        )
        self.assertIn(
            "Recusado sobrescrever",
            str(imm.get("overwrite_error") or ""),
            f"Mensagem inesperada de FileExistsError: {imm.get('overwrite_error')!r}",
        )
        self.assertIs(
            imm.get("sha256_preserved"),
            True,
            "SHA-256 do arquivo original foi alterado apos tentativa de sobrescrita.",
        )

    def test_04_artefato_f4_salvo_e_integro(self) -> None:
        """Confirma persistencia do artefato JSON da Feature 4 em data/tests/f4/."""
        artifact_path = Path(self.f4_result["artifact_path"])
        self.assertTrue(artifact_path.exists(), f"Artefato F4 nao encontrado: {artifact_path}")
        saved = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertEqual(saved.get("feature"), "F4_persistencia_imutavel_raw")
        self.assertEqual(
            saved.get("files_count"),
            self.f4_result["payload"]["files_count"],
        )
        self.assertIs(saved.get("immutability", {}).get("overwrite_blocked"), True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
