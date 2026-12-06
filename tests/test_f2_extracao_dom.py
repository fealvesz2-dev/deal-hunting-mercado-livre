#!/usr/bin/env python3
"""Teste da Feature 2: Extracao DOM da pagina /ofertas (extract_poly_cards.js)."""

from __future__ import annotations

import datetime
import json
import sys
import time
import unittest
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT_LOCAL = TESTS_DIR.parent
SCRIPTS_DIR = REPO_ROOT_LOCAL / "scripts"

for path_item in (TESTS_DIR, SCRIPTS_DIR):
    if str(path_item) not in sys.path:
        sys.path.insert(0, str(path_item))

from cascade_context import REPO_ROOT, save_test_artifact  # noqa: E402
from collect_ofertas import (  # noqa: E402
    AntiBotChallengeError,
    BLOCKED_URL_MARKERS,
)
from mcp_chrome_client import (  # noqa: E402
    ChromeDevToolsMcpClient,
    load_extract_script,
)
from process_ofertas import (  # noqa: E402
    clean_link_anuncio,
    extract_id_anuncio,
    normalize_text,
    parse_money,
)
from test_f1_conexao_mcp import OFERTAS_URL  # noqa: E402

MIN_ORGANIC_PER_PAGE = 45
MAX_ORGANIC_PER_PAGE = 48

EXPECTED_META_KEYS = {
    "url",
    "title",
    "pagina",
    "extracted_at",
    "authenticated",
    "grid_items_count",
    "total_cards",
    "organic_cards",
    "sponsored_cards",
    "next_url",
}

EXPECTED_CARD_KEYS = {
    "posicao",
    "produto",
    "href",
    "vendedor",
    "selo_oferta",
    "valor_de",
    "valor_para",
    "desconto_raw",
    "condicao_preco_raw",
    "parcelamento_raw",
    "cupom_raw",
    "frete_raw",
    "review_raw",
    "patrocinado",
}

OPTIONAL_STRING_FIELDS = (
    "vendedor",
    "selo_oferta",
    "valor_de",
    "desconto_raw",
    "condicao_preco_raw",
    "parcelamento_raw",
    "cupom_raw",
    "frete_raw",
    "review_raw",
)

CORE_SELECTOR_FIELDS = (
    "valor_de",
    "desconto_raw",
    "parcelamento_raw",
    "frete_raw",
    "review_raw",
)


def _compute_field_fill_counts(cards: list[dict[str, Any]]) -> dict[str, int]:
    """Conta quantos cards possuem cada uma das 14 chaves preenchidas (nao nulas/vazias)."""
    counts: dict[str, int] = {key: 0 for key in sorted(EXPECTED_CARD_KEYS)}
    for card in cards:
        for key in counts:
            val = card.get(key)
            if isinstance(val, bool):
                counts[key] += 1
            elif isinstance(val, int):
                counts[key] += 1
            elif isinstance(val, str) and val.strip() != "":
                counts[key] += 1
            elif val is not None:
                counts[key] += 1
    return counts


def run_f2_dom_extraction(
    existing_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Executa ou reutiliza a extracao DOM da pagina 1 de /ofertas e salva artefato em data/tests/f2/."""
    blocked = False
    url_now = ""

    if existing_snapshot is not None:
        snapshot = existing_snapshot
        source = "cascade_from_f1"
        t_extract_s = 0.0
        url_now = str(snapshot.get("meta", {}).get("url") or "")
        blocked = any(m in url_now.lower() for m in BLOCKED_URL_MARKERS)
    else:
        extract_fn = load_extract_script(REPO_ROOT)
        t0 = time.perf_counter()
        with ChromeDevToolsMcpClient(auto_connect=True) as client:
            page_id = client.new_page(OFERTAS_URL)
            keep_tab_open = False
            try:
                snapshot = client.evaluate_script(
                    page_id, extract_fn, wait_for_stable_dom=True
                )
                url_now = str(snapshot.get("meta", {}).get("url") or "")
                blocked = any(m in url_now.lower() for m in BLOCKED_URL_MARKERS)
                if blocked:
                    keep_tab_open = True
            finally:
                if not keep_tab_open:
                    try:
                        client.close_page(page_id)
                    except Exception:
                        pass
        t_extract_s = round(time.perf_counter() - t0, 3)
        source = "live_standalone"

    cards = snapshot.get("cards", [])
    field_fill_counts = _compute_field_fill_counts(cards)

    executed_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")

    payload: dict[str, Any] = {
        "feature": "F2_extracao_dom_pagina",
        "executed_at": executed_at,
        "source": source,
        "t_extract_s": t_extract_s,
        "field_fill_counts": field_fill_counts,
        "snapshot": snapshot,
    }

    artifact_path = save_test_artifact(
        "f2", f"f2_extracao_dom_{stamp}.json", payload
    )

    if blocked:
        raise AntiBotChallengeError(1, url_now)

    return {
        "payload": payload,
        "artifact_path": artifact_path,
    }


class TestF2ExtracaoDom(unittest.TestCase):
    """Valida contrato de metadados, abrangencia da grade e os 14 campos de extract_poly_cards.js."""

    LIVE_F2_RESULT: dict[str, Any] | None = None
    f2_result: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if cls.LIVE_F2_RESULT is not None:
            cls.f2_result = cls.LIVE_F2_RESULT
        else:
            cls.f2_result = run_f2_dom_extraction()

    def test_01_metadados_pagina_e_contrato_meta(self) -> None:
        """Valida presenca e formato das chaves de meta na pagina 1 de /ofertas."""
        meta = self.f2_result["payload"].get("snapshot", {}).get("meta", {})
        self.assertTrue(
            EXPECTED_META_KEYS.issubset(set(meta.keys())),
            f"Chaves ausentes em meta: {EXPECTED_META_KEYS - set(meta.keys())}",
        )
        self.assertEqual(meta.get("pagina"), 1, f"Pagina esperada 1, obtida {meta.get('pagina')!r}")
        extracted_at = str(meta.get("extracted_at") or "")
        self.assertRegex(
            extracted_at,
            r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$",
            f"Formato invalido de extracted_at: {extracted_at!r}",
        )
        self.assertIs(meta.get("authenticated"), True, "Sessao nao autenticada em meta.")
        self.assertGreater(int(meta.get("grid_items_count") or 0), 0)
        self.assertGreater(int(meta.get("total_cards") or 0), 0)
        next_url = str(meta.get("next_url") or "")
        self.assertIn("page=2", next_url, f"next_url invalido na pagina 1: {next_url!r}")

    def test_02_abrangencia_grade_e_posicoes_sequenciais(self) -> None:
        """Valida captura integral da grade (45..48 organicos + patrocinados) e posicoes 1..N."""
        snapshot = self.f2_result["payload"].get("snapshot", {})
        meta = snapshot.get("meta", {})
        cards = snapshot.get("cards", [])

        self.assertEqual(len(cards), int(meta["total_cards"]))
        self.assertEqual(int(meta["total_cards"]), int(meta["grid_items_count"]))

        organic = sum(1 for c in cards if not c.get("patrocinado"))
        sponsored = sum(1 for c in cards if c.get("patrocinado"))

        self.assertGreaterEqual(organic, MIN_ORGANIC_PER_PAGE)
        self.assertLessEqual(organic, MAX_ORGANIC_PER_PAGE)
        self.assertEqual(organic + sponsored, len(cards))
        self.assertEqual(sponsored % 3, 0, f"Patrocinados atipicos: {sponsored}")
        self.assertEqual(organic, int(meta["organic_cards"]))
        self.assertEqual(sponsored, int(meta["sponsored_cards"]))

        positions = [c.get("posicao") for c in cards]
        self.assertEqual(positions, list(range(1, len(cards) + 1)))

    def test_03_contrato_14_campos_e_obrigatorios_por_card(self) -> None:
        """Valida as 14 chaves esperadas e obrigatorios/tipos de cada card extraido."""
        cards = self.f2_result["payload"].get("snapshot", {}).get("cards", [])
        self.assertGreater(len(cards), 0)

        for card in cards:
            pos = card.get("posicao")
            self.assertEqual(
                set(card.keys()),
                EXPECTED_CARD_KEYS,
                f"Contrato de chaves divergente na pos {pos}: {set(card.keys())}",
            )

            produto = normalize_text(card.get("produto"))
            href = normalize_text(card.get("href"))
            aid = extract_id_anuncio(href)
            link = clean_link_anuncio(href)
            valor_para = parse_money(card.get("valor_para"))

            self.assertTrue(produto, f"produto vazio na pos {pos}")
            self.assertTrue(href, f"href vazio na pos {pos}")
            self.assertTrue(aid, f"id_anuncio nao extraido na pos {pos}: {href}")
            self.assertTrue(link.startswith("http"), f"link_anuncio invalido na pos {pos}: {link}")
            self.assertIsNotNone(valor_para, f"valor_para ausente na pos {pos}")
            assert valor_para is not None
            self.assertGreater(valor_para, 0, f"valor_para <= 0 na pos {pos}")
            self.assertIsInstance(
                card.get("patrocinado"),
                bool,
                f"patrocinado nao booleano na pos {pos}",
            )

            for opt_field in OPTIONAL_STRING_FIELDS:
                val = card.get(opt_field)
                self.assertTrue(
                    val is None or isinstance(val, str),
                    f"Campo {opt_field} na pos {pos} deve ser str ou None, obtido {type(val).__name__}",
                )
                if isinstance(val, str):
                    self.assertNotIn("\n", val, f"Quebra de linha em {opt_field} pos {pos}")
                    self.assertNotIn("\r", val, f"CR em {opt_field} pos {pos}")

    def test_04_seletores_opcionais_ativos_e_artefato_salvo(self) -> None:
        """Garante que os seletores principais do DOM continuam capturando dados e artefato foi salvo."""
        fill_counts = self.f2_result["payload"].get("field_fill_counts", {})
        for field_name in CORE_SELECTOR_FIELDS:
            self.assertGreater(
                int(fill_counts.get(field_name, 0)),
                0,
                f"Seletor '{field_name}' retornou 0 preenchimentos na pagina 1; possivel mudanca no DOM do ML.",
            )

        artifact_path = Path(self.f2_result["artifact_path"])
        self.assertTrue(artifact_path.exists(), f"Artefato F2 nao encontrado: {artifact_path}")
        saved = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertGreater(len(saved.get("snapshot", {}).get("cards", [])), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
