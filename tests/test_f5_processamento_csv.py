#!/usr/bin/env python3
"""Teste da Feature 5: Processamento offline, parsers e schema CSV (19 colunas)."""

from __future__ import annotations

import contextlib
import csv
import datetime
import io
import json
import sys
import unittest
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlparse

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT_LOCAL = TESTS_DIR.parent
SCRIPTS_DIR = REPO_ROOT_LOCAL / "scripts"

for path_item in (TESTS_DIR, SCRIPTS_DIR):
    if str(path_item) not in sys.path:
        sys.path.insert(0, str(path_item))

from cascade_context import TESTS_DATA_DIR, save_test_artifact  # noqa: E402
from process_ofertas import (  # noqa: E402
    COLUMNS,
    TRACKING_PARAMS,
    clean_frete,
    clean_link_anuncio,
    clean_vendedor,
    extract_id_anuncio,
    format_decimal,
    load_raw_snapshot,
    normalize_text,
    parse_desconto,
    parse_money,
    parse_quantidade_vendida_min,
    parse_review,
    process_snapshots,
    unwrap_click_url,
)
from test_ofertas_navegacao import discover_latest_batch  # noqa: E402

NULL_LITERALS = {"None", "NULL", "null", "NaN"}


def run_f5_csv_processing(
    input_paths: list[Path] | None = None,
) -> dict[str, Any]:
    """Processa snapshots em CSV isolado em data/tests/f5/ e valida schema/consistencia."""
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")

    if input_paths is None:
        source = "offline_latest_raw_batch"
        resolved_inputs = discover_latest_batch()
    else:
        source = "cascade_from_f4_validated_files"
        resolved_inputs = [Path(p) for p in input_paths]

    total_raw_cards = 0
    raw_seen_ids: set[str] = set()
    for path in resolved_inputs:
        snap = load_raw_snapshot(path)
        for card in snap.get("cards", []):
            total_raw_cards += 1
            aid = extract_id_anuncio(normalize_text(card.get("href")))
            if aid:
                raw_seen_ids.add(aid)

    output_csv = TESTS_DATA_DIR / "f5" / f"f5_ofertas_probe_{stamp}.csv"
    stdout_buf = io.StringIO()
    with contextlib.redirect_stdout(stdout_buf):
        exit_code = process_snapshots(
            resolved_inputs,
            output_csv,
            sample_per_page=0,
            random_sample=0,
        )

    has_utf8_bom = output_csv.exists() and output_csv.read_bytes().startswith(b"\xef\xbb\xbf")

    header: list[str] = []
    column_count_errors = 0
    if output_csv.exists():
        with output_csv.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f, delimiter=";")
            header = next(reader, [])
            for raw_row in reader:
                if len(raw_row) != len(COLUMNS):
                    column_count_errors += 1

    rows: list[dict[str, str]] = []
    if output_csv.exists():
        with output_csv.open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f, delimiter=";"))

    rows_count = len(rows)
    seen_csv_ids: set[str] = set()
    ids_with_value = 0
    fill_counts: dict[str, int] = {col: 0 for col in COLUMNS}
    null_literal_violations: list[str] = []
    empty_links = 0
    invalid_links = 0
    tracking_violations: list[str] = []
    numeric_violations: list[str] = []

    for idx, row in enumerate(rows, start=1):
        aid = row.get("id_anuncio", "")
        if aid:
            ids_with_value += 1
            seen_csv_ids.add(aid)

        for col in COLUMNS:
            val = row.get(col, "")
            if val != "":
                fill_counts[col] += 1
            if val in NULL_LITERALS:
                null_literal_violations.append(f"Linha {idx} ({col}): literal '{val}'")

        link = row.get("link_anuncio", "")
        if not link:
            empty_links += 1
        elif not (link.startswith("http://") or link.startswith("https://")):
            invalid_links += 1
        else:
            if "#" in link:
                tracking_violations.append(f"Linha {idx} ({aid}): fragmento '#' em link")
            parsed_link = urlparse(link)
            for k, _ in parse_qsl(parsed_link.query, keep_blank_values=True):
                if k.lower() in TRACKING_PARAMS:
                    tracking_violations.append(
                        f"Linha {idx} ({aid}): param tracking '{k}' em link"
                    )

        valor_para_str = row.get("valor_para", "")
        valor_de_str = row.get("valor_de", "")
        try:
            valor_para_val = float(valor_para_str)
            if valor_para_val <= 0:
                numeric_violations.append(
                    f"Linha {idx} ({aid}): valor_para <= 0 ({valor_para_str})"
                )
        except ValueError:
            valor_para_val = -1.0
            numeric_violations.append(
                f"Linha {idx} ({aid}): valor_para nao numerico ({valor_para_str!r})"
            )

        if valor_de_str:
            try:
                valor_de_val = float(valor_de_str)
                if valor_para_val > 0 and valor_para_val > valor_de_val:
                    numeric_violations.append(
                        f"Linha {idx} ({aid}): valor_para ({valor_para_val}) > valor_de ({valor_de_val})"
                    )
            except ValueError:
                numeric_violations.append(
                    f"Linha {idx} ({aid}): valor_de nao numerico ({valor_de_str!r})"
                )

        desconto_str = row.get("desconto", "")
        if desconto_str:
            if not desconto_str.isdigit() or not (1 <= int(desconto_str) <= 99):
                numeric_violations.append(
                    f"Linha {idx} ({aid}): desconto fora de 1..99 ({desconto_str!r})"
                )

        avaliacao_str = row.get("avaliacao", "")
        if avaliacao_str:
            try:
                av = float(avaliacao_str)
                if not (0.0 <= av <= 5.0):
                    numeric_violations.append(
                        f"Linha {idx} ({aid}): avaliacao fora de 0..5 ({avaliacao_str!r})"
                    )
            except ValueError:
                numeric_violations.append(
                    f"Linha {idx} ({aid}): avaliacao nao numerica ({avaliacao_str!r})"
                )

        patrocinado_str = row.get("patrocinado", "")
        if patrocinado_str not in {"true", "false"}:
            numeric_violations.append(
                f"Linha {idx} ({aid}): patrocinado invalido ({patrocinado_str!r})"
            )

        qtd_min_str = row.get("quantidade_vendida_min", "")
        if qtd_min_str:
            if not qtd_min_str.isdigit() or int(qtd_min_str) <= 0:
                numeric_violations.append(
                    f"Linha {idx} ({aid}): quantidade_vendida_min invalida ({qtd_min_str!r})"
                )

    sample_indices = sorted({0, rows_count // 2, rows_count - 1}) if rows_count > 0 else []
    sample_rows = [
        {
            "pagina": rows[i].get("pagina", ""),
            "posicao": rows[i].get("posicao", ""),
            "id_anuncio": rows[i].get("id_anuncio", ""),
            "produto": rows[i].get("produto", ""),
            "valor_para": rows[i].get("valor_para", ""),
            "desconto": rows[i].get("desconto", ""),
            "patrocinado": rows[i].get("patrocinado", ""),
            "link_anuncio": rows[i].get("link_anuncio", ""),
        }
        for i in sample_indices
    ]

    executed_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    payload: dict[str, Any] = {
        "feature": "F5_processamento_e_schema_csv",
        "executed_at": executed_at,
        "source": source,
        "input_files_count": len(resolved_inputs),
        "input_files": [str(p) for p in resolved_inputs],
        "output_csv": str(output_csv),
        "exit_code": exit_code,
        "has_utf8_bom": has_utf8_bom,
        "header": header,
        "column_count_errors": column_count_errors,
        "total_raw_cards": total_raw_cards,
        "unique_raw_ids": len(raw_seen_ids),
        "rows_count": rows_count,
        "unique_csv_ids": len(seen_csv_ids),
        "duplicates_in_csv": ids_with_value - len(seen_csv_ids),
        "fill_counts": fill_counts,
        "null_literal_violations": null_literal_violations,
        "empty_links": empty_links,
        "invalid_links": invalid_links,
        "tracking_violations": tracking_violations,
        "numeric_violations": numeric_violations,
        "sample_rows": sample_rows,
    }

    artifact_path = save_test_artifact(
        "f5", f"f5_processamento_csv_{stamp}.json", payload
    )

    return {
        "payload": payload,
        "artifact_path": artifact_path,
        "output_csv": output_csv,
    }


class TestF5ProcessamentoCsv(unittest.TestCase):
    """Valida parsers unitarios, schema CSV (19 colunas), deduplicacao e consistencia."""

    LIVE_F5_RESULT: dict[str, Any] | None = None
    f5_result: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if cls.LIVE_F5_RESULT is not None:
            cls.f5_result = cls.LIVE_F5_RESULT
        else:
            cls.f5_result = run_f5_csv_processing()

    def test_01_parsers_unitarios_e_casos_de_borda(self) -> None:
        """Valida funcoes de parsing e limpeza de process_ofertas.py em casos de borda."""
        self.assertEqual(normalize_text("  Tv\n\u00a0Smart   4K  "), "Tv Smart 4K")
        self.assertEqual(normalize_text(None), "")

        self.assertEqual(parse_money("R$ 5.683,90"), 5683.9)
        self.assertEqual(parse_money("R$ 189"), 189.0)
        self.assertIsNone(parse_money(None))
        self.assertEqual(format_decimal(189.9, 2), "189.90")
        self.assertEqual(format_decimal(None, 2), "")

        self.assertEqual(parse_desconto("52% OFF"), 52)
        self.assertIsNone(parse_desconto(""))

        self.assertEqual(parse_review("4.9 | +10mil vendidos"), (4.9, "+10mil vendidos"))
        self.assertEqual(parse_review(""), (None, ""))

        self.assertEqual(parse_quantidade_vendida_min("+100mil vendidos"), 100000)
        self.assertEqual(parse_quantidade_vendida_min("+500 vendidos"), 500)
        self.assertIsNone(parse_quantidade_vendida_min(""))

        wrapped = (
            "https://click1.mercadolivre.com.br/mclics/clicks/external/MLB/count"
            "?url=https%3A%2F%2Fwww.mercadolivre.com.br%2Fproduto%2Fp%2FMLB54014512%3Ftracking_id%3Dabc%23polycard"
        )
        self.assertEqual(
            unwrap_click_url(wrapped),
            "https://www.mercadolivre.com.br/produto/p/MLB54014512?tracking_id=abc#polycard",
        )
        self.assertEqual(extract_id_anuncio(wrapped), "MLB54014512")
        self.assertEqual(
            extract_id_anuncio("https://www.mercadolivre.com.br/item/up/MLBU123456"),
            "MLBU123456",
        )
        self.assertEqual(
            extract_id_anuncio("https://produto.mercadolivre.com.br/MLB-987654-item-_JM"),
            "MLB987654",
        )

        self.assertEqual(
            clean_link_anuncio(
                "https://www.mercadolivre.com.br/item/p/MLB54014512?tracking_id=xyz&keep=1#poly"
            ),
            "https://www.mercadolivre.com.br/item/p/MLB54014512?keep=1",
        )
        self.assertEqual(clean_vendedor("Por Loja Oficial"), "Loja Oficial")
        self.assertEqual(clean_frete("Frete grátisFrete grátis"), "Frete grátis")

    def test_02_schema_csv_19_colunas_encoding_e_delimitador(self) -> None:
        """Valida exit_code=0, UTF-8-SIG (BOM), delimitador ';' e exatas 19 colunas do schema."""
        payload = self.f5_result["payload"]
        output_csv = Path(payload["output_csv"])

        self.assertEqual(payload.get("exit_code"), 0, "process_snapshots retornou erro de validacao.")
        self.assertTrue(output_csv.exists(), f"CSV de sonda nao encontrado: {output_csv}")
        self.assertIs(payload.get("has_utf8_bom"), True, "CSV sem BOM UTF-8-SIG.")
        self.assertEqual(len(payload.get("header", [])), 19)
        self.assertEqual(payload.get("header"), COLUMNS)
        self.assertEqual(payload.get("column_count_errors"), 0)
        self.assertGreater(int(payload.get("rows_count", 0)), 0)

    def test_03_deduplicacao_consistencia_e_links(self) -> None:
        """Valida deduplicacao por id_anuncio, consistencia numerica, nulos e links limpos."""
        payload = self.f5_result["payload"]
        self.assertEqual(payload.get("duplicates_in_csv"), 0)
        self.assertEqual(payload.get("unique_csv_ids"), payload.get("unique_raw_ids"))
        self.assertEqual(payload.get("null_literal_violations"), [])
        self.assertEqual(payload.get("numeric_violations"), [])
        self.assertEqual(payload.get("empty_links"), 0)
        self.assertEqual(payload.get("invalid_links"), 0)
        self.assertEqual(payload.get("tracking_violations"), [])

    def test_04_artefato_f5_salvo_e_integro(self) -> None:
        """Confirma persistencia do artefato JSON da Feature 5 em data/tests/f5/."""
        artifact_path = Path(self.f5_result["artifact_path"])
        self.assertTrue(artifact_path.exists(), f"Artefato F5 nao encontrado: {artifact_path}")
        saved = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertEqual(saved.get("feature"), "F5_processamento_e_schema_csv")
        self.assertEqual(saved.get("rows_count"), self.f5_result["payload"]["rows_count"])
        self.assertEqual(saved.get("header"), COLUMNS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
