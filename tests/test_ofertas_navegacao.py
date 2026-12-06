#!/usr/bin/env python3
"""Teste especifico da pagina de ofertas (/ofertas): autenticacao, navegacao, abrangencia e amostra arbitraria."""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from collect_ofertas import (  # noqa: E402
    BLOCKED_URL_MARKERS,
    DEFAULT_PAGE_DELAY_SECONDS,
)
from process_ofertas import (  # noqa: E402
    clean_link_anuncio,
    extract_id_anuncio,
    load_raw_snapshot,
    normalize_text,
    parse_money,
    pick_random_sample,
)

MIN_ORGANIC_PER_PAGE = 45
MAX_ORGANIC_PER_PAGE = 48


def discover_latest_batch() -> list[Path]:
    """Localiza o lote mais recente de paginas em data/raw/ (ou usa ML_TEST_RAW_GLOB)."""
    custom_glob = os.environ.get("ML_TEST_RAW_GLOB")
    if custom_glob:
        paths = sorted(Path(p) for p in glob.glob(custom_glob))
        if not paths:
            raise FileNotFoundError(
                f"Nenhum arquivo encontrado para ML_TEST_RAW_GLOB='{custom_glob}'"
            )
        return paths

    all_pages = sorted((REPO_ROOT / "data" / "raw").glob("ofertas_ml_*_p*.json"))
    if not all_pages:
        raise FileNotFoundError(
            "Nenhum lote multi-pagina encontrado em data/raw/ofertas_ml_*_p*.json"
        )

    batches: dict[str, list[Path]] = {}
    for p in all_pages:
        match = re.match(r"^(ofertas_ml_\d{4}-\d{2}-\d{2}_\d{4})_p\d+\.json$", p.name)
        if match:
            batches.setdefault(match.group(1), []).append(p)

    if not batches:
        raise FileNotFoundError("Nenhum arquivo no padrao ofertas_ml_YYYY-MM-DD_HHMM_pXX.json")

    latest_prefix = sorted(batches.keys())[-1]
    return sorted(batches[latest_prefix])


class TestOfertasNavegacaoEAbrangencia(unittest.TestCase):
    """Valida sessao autenticada, navegacao sequencial em /ofertas, abrangencia e amostra arbitraria."""

    LIVE_SNAPSHOTS: list[tuple[str, dict[str, Any]]] | None = None
    snapshots: list[tuple[str, dict[str, Any]]] = []

    @classmethod
    def setUpClass(cls) -> None:
        if cls.LIVE_SNAPSHOTS is not None:
            cls.snapshots = list(cls.LIVE_SNAPSHOTS)
        else:
            batch_paths = discover_latest_batch()
            cls.snapshots = [(p.name, load_raw_snapshot(p)) for p in batch_paths]
        cls.snapshots.sort(key=lambda item: int(item[1].get("meta", {}).get("pagina", 0)))

    def test_01_autenticacao_e_sem_antibot(self) -> None:
        """Garante que nenhuma pagina de /ofertas sofreu bloqueio anti-bot e que a sessao esta autenticada."""
        self.assertGreaterEqual(len(self.snapshots), 1, "Nenhuma pagina coletada para validacao.")
        for label, snap in self.snapshots:
            meta = snap.get("meta", {})
            url = str(meta.get("url") or "")
            title = str(meta.get("title") or "")

            self.assertIn("/ofertas", url.lower(), f"URL fora de /ofertas em {label}: {url}")
            for marker in BLOCKED_URL_MARKERS:
                self.assertNotIn(
                    marker,
                    url.lower(),
                    f"Bloqueio anti-bot detectado em {label}: {url}",
                )
            self.assertIn("ofertas", title.lower(), f"Titulo inesperado em {label}: {title}")
            if "authenticated" in meta:
                self.assertTrue(
                    meta["authenticated"],
                    f"Sessao nao autenticada detectada em {label}",
                )

    def test_02_navegacao_sequencial_ofertas(self) -> None:
        """Valida sequencia 1..N em /ofertas, delay padrao (2.0s), paginacao e renovacao organica."""
        self.assertEqual(
            DEFAULT_PAGE_DELAY_SECONDS,
            2.0,
            "Delay padrao do coletor principal deve ser 2.0s.",
        )
        paginas = [int(snap["meta"]["pagina"]) for _, snap in self.snapshots]
        expected = list(range(1, len(self.snapshots) + 1))
        self.assertEqual(paginas, expected, f"Paginas fora de sequencia: {paginas}")

        seen_organic_ids: set[str] = set()
        total_pages = len(self.snapshots)
        for label, snap in self.snapshots:
            meta = snap["meta"]
            pagina = int(meta["pagina"])
            if pagina < total_pages and pagina < 20:
                next_url = str(meta.get("next_url") or "")
                self.assertIn(
                    f"page={pagina + 1}",
                    next_url,
                    f"next_url invalido na pagina {pagina} ({label}): {next_url}",
                )

            organic_ids = [
                extract_id_anuncio(normalize_text(card.get("href")))
                for card in snap["cards"]
                if not card.get("patrocinado")
            ]
            organic_ids = [aid for aid in organic_ids if aid]
            new_ids = [aid for aid in organic_ids if aid not in seen_organic_ids]
            self.assertGreaterEqual(
                len(new_ids),
                len(organic_ids) * 0.5,
                f"Pagina {pagina} trouxe poucos anuncios organicos ineditos ({len(new_ids)}/{len(organic_ids)}).",
            )
            seen_organic_ids.update(organic_ids)

    def test_03_abrangencia_completa_por_pagina(self) -> None:
        """Valida captura de 100% da grade exibida (45..48 organicos + patrocinados) em cada pagina."""
        for label, snap in self.snapshots:
            meta = snap["meta"]
            cards = snap["cards"]
            pagina = meta["pagina"]

            self.assertEqual(
                len(cards),
                int(meta["total_cards"]),
                f"Divergencia len(cards) vs meta.total_cards na pagina {pagina} ({label})",
            )
            if "grid_items_count" in meta and meta["grid_items_count"]:
                self.assertEqual(
                    int(meta["total_cards"]),
                    int(meta["grid_items_count"]),
                    f"Nem todos os cards da grade foram capturados na pagina {pagina} ({label})",
                )

            organic = sum(1 for c in cards if not c.get("patrocinado"))
            sponsored = sum(1 for c in cards if c.get("patrocinado"))
            self.assertGreaterEqual(
                organic,
                MIN_ORGANIC_PER_PAGE,
                f"Pagina {pagina} teve {organic} organicos (minimo esperado: {MIN_ORGANIC_PER_PAGE}).",
            )
            self.assertLessEqual(
                organic,
                MAX_ORGANIC_PER_PAGE,
                f"Pagina {pagina} teve {organic} organicos (maximo esperado: {MAX_ORGANIC_PER_PAGE}).",
            )
            self.assertEqual(organic + sponsored, len(cards))
            self.assertEqual(
                sponsored % 3,
                0,
                f"Quantidade atipica de patrocinados na pagina {pagina}: {sponsored}",
            )

            for card in cards:
                pos = card.get("posicao")
                href = normalize_text(card.get("href"))
                aid = extract_id_anuncio(href)
                produto = normalize_text(card.get("produto"))
                valor_para = parse_money(card.get("valor_para"))
                link = clean_link_anuncio(href)

                self.assertTrue(aid, f"id_anuncio vazio na pagina {pagina} pos {pos}")
                self.assertTrue(produto, f"produto vazio na pagina {pagina} pos {pos}")
                self.assertIsNotNone(
                    valor_para, f"valor_para ausente na pagina {pagina} pos {pos}"
                )
                assert valor_para is not None
                self.assertGreater(
                    valor_para, 0, f"valor_para <= 0 na pagina {pagina} pos {pos}"
                )
                self.assertTrue(
                    link.startswith("http"),
                    f"link_anuncio invalido na pagina {pagina} pos {pos}: {link}",
                )

    def test_04_coleta_arbitraria_para_conferimento_manual(self) -> None:
        """Sorteia 1 anuncio por pagina coletada e valida integridade da amostra."""
        by_page: dict[str, list[dict[str, str]]] = {}
        for _, snap in self.snapshots:
            pagina = str(snap["meta"]["pagina"])
            page_rows: list[dict[str, str]] = []
            for card in snap["cards"]:
                href = normalize_text(card.get("href"))
                valor_para = parse_money(card.get("valor_para"))
                page_rows.append(
                    {
                        "pagina": pagina,
                        "posicao": str(card.get("posicao") or ""),
                        "id_anuncio": extract_id_anuncio(href),
                        "produto": normalize_text(card.get("produto")),
                        "valor_para": f"{valor_para:.2f}" if valor_para is not None else "",
                        "patrocinado": "true" if card.get("patrocinado") else "false",
                        "link_anuncio": clean_link_anuncio(href),
                    }
                )
            by_page[pagina] = page_rows

        expected_count = len(self.snapshots)
        sample = pick_random_sample(by_page, expected_count)
        self.assertEqual(len(sample), expected_count)
        self.assertEqual(
            {item["pagina"] for item in sample},
            {str(i) for i in range(1, expected_count + 1)},
        )
        for item in sample:
            self.assertTrue(item["id_anuncio"])
            self.assertTrue(item["produto"])
            self.assertGreater(float(item["valor_para"]), 0.0)
            self.assertTrue(item["link_anuncio"].startswith("http"))


def print_arbitrary_sample() -> None:
    """Imprime amostra arbitraria de anuncios (1 por pagina) para conferimento manual."""
    batch_paths = discover_latest_batch()
    by_page: dict[str, list[dict[str, str]]] = {}
    for path in batch_paths:
        snap = load_raw_snapshot(path)
        pagina = str(snap["meta"]["pagina"])
        for card in snap["cards"]:
            href = normalize_text(card.get("href"))
            valor_para = parse_money(card.get("valor_para"))
            by_page.setdefault(pagina, []).append(
                {
                    "pagina": pagina,
                    "posicao": str(card.get("posicao") or ""),
                    "id_anuncio": extract_id_anuncio(href),
                    "produto": normalize_text(card.get("produto")),
                    "valor_para": f"{valor_para:.2f}" if valor_para is not None else "",
                    "patrocinado": "true" if card.get("patrocinado") else "false",
                    "link_anuncio": clean_link_anuncio(href),
                }
            )
    sample = pick_random_sample(by_page, len(batch_paths))
    print("\n=== AMOSTRA ARBITRARIA (VALIDACAO DE /OFERTAS) ===")
    for item in sample:
        print(json.dumps(item, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--show-sample", action="store_true")
    known_args, remaining = parser.parse_known_args()

    result = unittest.main(argv=[sys.argv[0], *remaining], exit=False, verbosity=2)
    if result.result.wasSuccessful() and known_args.show_sample:
        print_arbitrary_sample()
    sys.exit(0 if result.result.wasSuccessful() else 1)
