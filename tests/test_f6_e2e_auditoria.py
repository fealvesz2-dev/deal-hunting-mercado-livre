#!/usr/bin/env python3
"""Teste da Feature 6: Fluxo E2E (raw -> CSV) e auditoria manual."""

from __future__ import annotations

import contextlib
import csv
import datetime
import io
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
from collect_ofertas import BLOCKED_URL_MARKERS  # noqa: E402
from process_ofertas import (  # noqa: E402
    COLUMNS,
    clean_link_anuncio,
    extract_id_anuncio,
    format_decimal,
    load_raw_snapshot,
    normalize_text,
    parse_money,
    pick_random_sample,
    process_snapshots,
)
from test_ofertas_navegacao import (  # noqa: E402
    MAX_ORGANIC_PER_PAGE,
    MIN_ORGANIC_PER_PAGE,
    discover_latest_batch,
)

TRACEABILITY_FIELDS = (
    "pagina",
    "posicao",
    "data_extracao",
    "produto",
    "valor_para",
    "patrocinado",
    "link_anuncio",
)

DEFAULT_SAMPLE_RATIO = 0.03
MIN_PIX_ORGANIC_PER_PAGE = 5
PIX_BASELINE_MIN_HEALTHY = 10


def compute_default_sample_size(
    total_cards: int, ratio: float = DEFAULT_SAMPLE_RATIO
) -> int:
    """Calcula o tamanho padrao da amostra (3% dos cards explorados, minimo 1)."""
    if total_cards <= 0:
        return 0
    return max(1, round(total_cards * ratio))


def _resolve_or_generate_csv(
    raw_paths: list[Path], stamp: str
) -> tuple[Path, str, int]:
    """Localiza o CSV de producao correspondente ou gera um CSV de sonda isolado em data/tests/f6/."""
    prefix = re.sub(r"_p\d+\.json$", "", raw_paths[0].name)
    candidate_csv = REPO_ROOT / "data" / "processed" / f"{prefix}.csv"
    if candidate_csv.exists():
        return candidate_csv, "production_processed_csv", 0

    probe_csv = TESTS_DATA_DIR / "f6" / f"f6_ofertas_probe_{stamp}.csv"
    probe_csv.parent.mkdir(parents=True, exist_ok=True)
    stdout_buf = io.StringIO()
    with contextlib.redirect_stdout(stdout_buf):
        exit_code = process_snapshots(
            raw_paths,
            probe_csv,
            sample_per_page=0,
            random_sample=0,
        )
    return probe_csv, "generated_probe_csv", exit_code


def run_f6_e2e_audit(
    raw_paths: list[Path] | None = None,
    csv_path: Path | None = None,
    sample_count: int | None = None,
) -> dict[str, Any]:
    """Valida rastreabilidade E2E (raw -> CSV), abrangencia por pagina e amostra para auditoria."""
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")

    if raw_paths is None:
        source = "offline_latest_raw_batch"
        resolved_raw_paths = discover_latest_batch()
    else:
        source = "cascade_from_f4_f5"
        resolved_raw_paths = [Path(p) for p in raw_paths]

    if csv_path is not None:
        resolved_csv_path = Path(csv_path)
        csv_source = "cascade_f5_csv"
        process_exit_code = 0
    else:
        resolved_csv_path, csv_source, process_exit_code = _resolve_or_generate_csv(
            resolved_raw_paths, stamp
        )

    seen_organic: set[str] = set()
    page_coverage: list[dict[str, Any]] = []
    first_raw_by_id: dict[str, dict[str, Any]] = {}
    raw_pages: set[str] = set()
    total_raw_cards = 0

    for path in resolved_raw_paths:
        snap = load_raw_snapshot(path)
        meta = snap.get("meta", {})
        cards = snap.get("cards", [])

        extracted_at = normalize_text(meta.get("extracted_at"))
        data_extracao = extracted_at[:10] if len(extracted_at) >= 10 else ""
        pagina_str = str(meta.get("pagina") or 1)
        pagina_int = int(meta.get("pagina") or 0)
        raw_pages.add(pagina_str)

        url = str(meta.get("url") or "")
        blocked = any(m in url.lower() for m in BLOCKED_URL_MARKERS)

        organic_cards = [c for c in cards if not c.get("patrocinado")]
        sponsored_cards = [c for c in cards if c.get("patrocinado")]

        organic_ids = [
            extract_id_anuncio(normalize_text(c.get("href"))) for c in organic_cards
        ]
        organic_ids = [aid for aid in organic_ids if aid]
        new_organic_ids = sum(1 for aid in organic_ids if aid not in seen_organic)
        seen_organic.update(organic_ids)

        grid_count = meta.get("grid_items_count")
        pix_organic_cards = sum(
            1
            for c in organic_cards
            if normalize_text(c.get("condicao_preco_raw")).lower() == "no pix"
        )
        coverage_ok = (
            MIN_ORGANIC_PER_PAGE <= len(organic_cards) <= MAX_ORGANIC_PER_PAGE
        ) and (grid_count is None or int(grid_count) == len(cards))

        page_coverage.append(
            {
                "pagina": pagina_int,
                "file": path.name,
                "total_cards": len(cards),
                "organic_cards": len(organic_cards),
                "sponsored_cards": len(sponsored_cards),
                "pix_organic_cards": pix_organic_cards,
                "grid_items_count": grid_count,
                "new_organic_ids": new_organic_ids,
                "blocked": blocked,
                "coverage_ok": coverage_ok,
            }
        )

        for card in cards:
            total_raw_cards += 1
            href = normalize_text(card.get("href"))
            aid = extract_id_anuncio(href)
            if aid and aid not in first_raw_by_id:
                first_raw_by_id[aid] = {
                    "pagina": pagina_str,
                    "posicao": str(card.get("posicao") or ""),
                    "data_extracao": data_extracao,
                    "produto": normalize_text(card.get("produto")),
                    "valor_para": format_decimal(parse_money(card.get("valor_para")), 2),
                    "patrocinado": "true" if bool(card.get("patrocinado")) else "false",
                    "link_anuncio": clean_link_anuncio(href),
                    "raw_href": href,
                }

    page_coverage.sort(key=lambda item: int(item.get("pagina", 0)))
    max_pix_organic = max(
        (int(p.get("pix_organic_cards", 0)) for p in page_coverage), default=0
    )
    for p in page_coverage:
        pix_org = int(p.get("pix_organic_cards", 0))
        p["degraded_no_pix"] = (pix_org == 0) or (
            max_pix_organic >= PIX_BASELINE_MIN_HEALTHY
            and pix_org < MIN_PIX_ORGANIC_PER_PAGE
        )
    degraded_pages = [
        int(p["pagina"]) for p in page_coverage if p.get("degraded_no_pix")
    ]
    pix_organic_total = sum(int(p.get("pix_organic_cards", 0)) for p in page_coverage)

    csv_header: list[str] = []
    csv_rows: list[dict[str, str]] = []
    if resolved_csv_path.exists():
        with resolved_csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter=";")
            csv_header = list(reader.fieldnames or [])
            csv_rows = list(reader)

    csv_header_ok = csv_header == COLUMNS
    csv_ids: set[str] = set()
    csv_pages: set[str] = set()
    by_page_csv: dict[str, list[dict[str, str]]] = {}
    traceability_mismatches: list[str] = []

    for idx, row in enumerate(csv_rows, start=1):
        aid = row.get("id_anuncio", "")
        if aid:
            csv_ids.add(aid)
        pagina_val = row.get("pagina", "")
        if pagina_val:
            csv_pages.add(pagina_val)
        by_page_csv.setdefault(pagina_val, []).append(row)

        raw_ref = first_raw_by_id.get(aid)
        if raw_ref is None:
            traceability_mismatches.append(
                f"Linha {idx}: id_anuncio '{aid}' ausente nos snapshots raw."
            )
            continue

        for field_name in TRACEABILITY_FIELDS:
            csv_val = row.get(field_name, "")
            raw_val = raw_ref.get(field_name, "")
            if csv_val != raw_val:
                traceability_mismatches.append(
                    f"Linha {idx} ({aid}) campo '{field_name}': "
                    f"csv={csv_val!r} != raw={raw_val!r}"
                )

    missing_pages = sorted(
        raw_pages - csv_pages, key=lambda p: int(p) if p.isdigit() else 9999
    )
    missing_ids_in_csv = len(set(first_raw_by_id.keys()) - csv_ids)
    extra_ids_in_csv = len(csv_ids - set(first_raw_by_id.keys()))

    if sample_count is None:
        sample_mode = "auto_3pct"
        resolved_sample_count = compute_default_sample_size(total_raw_cards)
    else:
        sample_mode = "manual"
        resolved_sample_count = max(sample_count, 0)
    effective_sample = min(resolved_sample_count, len(csv_rows))
    picked = pick_random_sample(by_page_csv, effective_sample)
    audit_sample: list[dict[str, Any]] = []
    for item in picked:
        aid = item.get("id_anuncio", "")
        raw_ref = first_raw_by_id.get(aid)
        raw_match = bool(
            raw_ref is not None
            and item.get("produto", "") == raw_ref.get("produto", "")
            and item.get("valor_para", "") == raw_ref.get("valor_para", "")
            and item.get("link_anuncio", "") == raw_ref.get("link_anuncio", "")
        )
        audit_sample.append(
            {
                "pagina": item.get("pagina", ""),
                "posicao": item.get("posicao", ""),
                "id_anuncio": aid,
                "produto": item.get("produto", ""),
                "valor_de": item.get("valor_de", ""),
                "valor_para": item.get("valor_para", ""),
                "desconto": item.get("desconto", ""),
                "avaliacao": item.get("avaliacao", ""),
                "quantidade_vendida": item.get("quantidade_vendida", ""),
                "patrocinado": item.get("patrocinado", ""),
                "link_anuncio": item.get("link_anuncio", ""),
                "raw_match": raw_match,
            }
        )

    executed_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    payload: dict[str, Any] = {
        "feature": "F6_e2e_e_auditoria_manual",
        "executed_at": executed_at,
        "source": source,
        "csv_source": csv_source,
        "process_exit_code": process_exit_code,
        "raw_files_count": len(resolved_raw_paths),
        "raw_files": [str(p) for p in resolved_raw_paths],
        "csv_path": str(resolved_csv_path),
        "csv_header_ok": csv_header_ok,
        "pages_count": len(page_coverage),
        "total_raw_cards": total_raw_cards,
        "unique_raw_ids": len(first_raw_by_id),
        "csv_rows_count": len(csv_rows),
        "missing_pages": missing_pages,
        "missing_ids_in_csv": missing_ids_in_csv,
        "extra_ids_in_csv": extra_ids_in_csv,
        "traceability_mismatches": traceability_mismatches,
        "pix_organic_total": pix_organic_total,
        "degraded_pages": degraded_pages,
        "page_coverage": page_coverage,
        "sample_mode": sample_mode,
        "sample_requested": resolved_sample_count,
        "audit_sample": audit_sample,
    }

    artifact_path = save_test_artifact(
        "f6", f"f6_e2e_auditoria_{stamp}.json", payload
    )

    return {
        "payload": payload,
        "artifact_path": artifact_path,
        "csv_path": resolved_csv_path,
    }


class TestF6E2EAuditoria(unittest.TestCase):
    """Valida rastreabilidade E2E (raw -> CSV), abrangencia por pagina e amostra manual."""

    LIVE_F6_RESULT: dict[str, Any] | None = None
    f6_result: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if cls.LIVE_F6_RESULT is not None:
            cls.f6_result = cls.LIVE_F6_RESULT
        else:
            cls.f6_result = run_f6_e2e_audit()

    def test_01_rastreabilidade_raw_para_csv(self) -> None:
        """Valida equivalencia 1:1 entre cards unicos do raw e linhas do CSV final."""
        payload = self.f6_result["payload"]
        self.assertEqual(payload.get("process_exit_code"), 0)
        self.assertIs(payload.get("csv_header_ok"), True)
        self.assertGreater(int(payload.get("csv_rows_count", 0)), 0)
        self.assertEqual(
            payload.get("csv_rows_count"),
            payload.get("unique_raw_ids"),
        )
        self.assertEqual(payload.get("missing_ids_in_csv"), 0)
        self.assertEqual(payload.get("extra_ids_in_csv"), 0)
        self.assertEqual(payload.get("missing_pages"), [])
        self.assertEqual(payload.get("traceability_mismatches"), [])

    def test_02_abrangencia_consolidada_por_pagina(self) -> None:
        """Valida ausencia de bloqueio anti-bot e abrangencia 45..48 organicos em todas as paginas."""
        payload = self.f6_result["payload"]
        coverage = payload.get("page_coverage", [])
        self.assertGreater(int(payload.get("pages_count", 0)), 0)
        self.assertEqual(len(coverage), int(payload.get("pages_count", 0)))
        for page in coverage:
            self.assertIs(
                page.get("blocked"),
                False,
                f"Pagina {page.get('pagina')} marcada como bloqueada.",
            )
            self.assertIs(
                page.get("coverage_ok"),
                True,
                f"Abrangencia fora do esperado na pagina {page.get('pagina')}: {page}",
            )

    def test_03_integridade_precos_pix_sem_pagina_degradada(self) -> None:
        """Detecta paginas degradadas com queda anomala/zero de precos 'no Pix' nos organicos."""
        payload = self.f6_result["payload"]
        degraded_pages = payload.get("degraded_pages", [])
        summary = [
            f"P{p.get('pagina')}: Pix(Org)={p.get('pix_organic_cards')}/{p.get('organic_cards')}"
            for p in payload.get("page_coverage", [])
            if p.get("degraded_no_pix")
        ]
        self.assertEqual(
            degraded_pages,
            [],
            f"Paginas degradadas detectadas (fallback sem Pix nos organicos): {degraded_pages}. Detalhe por pagina: {summary}",
        )

    def test_04_amostra_auditoria_manual_valida(self) -> None:
        """Valida amostra arbitrária do CSV com correspondencia exata nos snapshots raw."""
        payload = self.f6_result["payload"]
        sample_requested = int(payload.get("sample_requested", 0))
        csv_rows_count = int(payload.get("csv_rows_count", 0))
        audit_sample = payload.get("audit_sample", [])

        expected_len = min(max(sample_requested, 0), csv_rows_count)
        self.assertEqual(len(audit_sample), expected_len)
        if expected_len > 0:
            self.assertGreater(len(audit_sample), 0)

        for item in audit_sample:
            self.assertTrue(item.get("id_anuncio"))
            self.assertTrue(item.get("produto"))
            self.assertGreater(float(item.get("valor_para") or 0), 0.0)
            self.assertIn(item.get("patrocinado"), {"true", "false"})
            link = str(item.get("link_anuncio") or "")
            self.assertTrue(
                link.startswith(("http://", "https://")),
                f"Link invalido na amostra: {link}",
            )
            self.assertIs(item.get("raw_match"), True)

    def test_05_artefato_f6_salvo_e_integro(self) -> None:
        """Confirma persistencia do artefato JSON da Feature 6 em data/tests/f6/."""
        artifact_path = Path(self.f6_result["artifact_path"])
        self.assertTrue(artifact_path.exists(), f"Artefato F6 nao encontrado: {artifact_path}")
        saved = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertEqual(saved.get("feature"), "F6_e2e_e_auditoria_manual")
        self.assertEqual(
            saved.get("csv_rows_count"), self.f6_result["payload"]["csv_rows_count"]
        )
        self.assertEqual(
            len(saved.get("audit_sample", [])),
            len(self.f6_result["payload"]["audit_sample"]),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
