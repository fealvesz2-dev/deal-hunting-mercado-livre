#!/usr/bin/env python3
"""Teste da Feature 3: Navegacao multi-pagina em /ofertas e controle de ritmo."""

from __future__ import annotations

import datetime
import json
import sys
import time
import unittest
from pathlib import Path
from typing import Any, Callable

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT_LOCAL = TESTS_DIR.parent
SCRIPTS_DIR = REPO_ROOT_LOCAL / "scripts"

for path_item in (TESTS_DIR, SCRIPTS_DIR):
    if str(path_item) not in sys.path:
        sys.path.insert(0, str(path_item))

from cascade_context import save_test_artifact  # noqa: E402
from collect_ofertas import (  # noqa: E402
    BLOCKED_URL_MARKERS,
    DEFAULT_PAGE_DELAY_SECONDS,
    collect_ofertas_live,
)
from mcp_chrome_client import ChromeDevToolsMcpClient  # noqa: E402
from process_ofertas import extract_id_anuncio, normalize_text  # noqa: E402

DEFAULT_F3_PAGES = 5
MIN_ORGANIC_PER_PAGE = 45
MAX_ORGANIC_PER_PAGE = 48


def run_f3_navigation(
    pages: int = DEFAULT_F3_PAGES,
    delay: float = DEFAULT_PAGE_DELAY_SECONDS,
    save_raw: bool = False,
    on_page_collected: Callable[[int, int, dict[str, Any]], None] | None = None,
    mcp_client: ChromeDevToolsMcpClient | None = None,
    close_tab_on_exit: bool = True,
) -> dict[str, Any]:
    """Executa o coletor principal em multiplas paginas medindo o ritmo real e salva artefato F3."""
    if pages < 2:
        raise ValueError(
            f"Feature 3 exige ao menos 2 paginas para validar paginacao/delay (recebido: {pages})."
        )

    telemetry: dict[str, Any] = {}
    t_start = time.perf_counter()

    snapshots, mode_label = collect_ofertas_live(
        pages=pages,
        delay=delay,
        save_raw=save_raw,
        on_page_collected=on_page_collected,
        telemetry=telemetry,
        mcp_client=mcp_client,
        close_tab_on_exit=close_tab_on_exit,
    )
    total_elapsed_s = round(time.perf_counter() - t_start, 3)

    page_intervals_s: list[float] = list(telemetry.get("page_intervals_s", []))

    seen_organic: set[str] = set()
    page_summary: list[dict[str, Any]] = []
    for idx, (_, snap) in enumerate(snapshots):
        meta = snap.get("meta", {})
        cards = snap.get("cards", [])
        organic_ids = [
            extract_id_anuncio(normalize_text(card.get("href")))
            for card in cards
            if not card.get("patrocinado")
        ]
        organic_ids = [aid for aid in organic_ids if aid]
        new_organic = sum(1 for aid in organic_ids if aid not in seen_organic)
        seen_organic.update(organic_ids)

        interval_from_prev = page_intervals_s[idx - 1] if idx > 0 and idx - 1 < len(page_intervals_s) else None
        page_summary.append(
            {
                "pagina": int(meta.get("pagina", 0)),
                "total_cards": len(cards),
                "organic_cards": sum(1 for c in cards if not c.get("patrocinado")),
                "sponsored_cards": sum(1 for c in cards if c.get("patrocinado")),
                "new_organic_ids": new_organic,
                "next_url": meta.get("next_url"),
                "interval_from_prev_s": interval_from_prev,
            }
        )

    executed_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")

    payload: dict[str, Any] = {
        "feature": "F3_navegacao_multipagina_e_ritmo",
        "executed_at": executed_at,
        "pages_requested": pages,
        "delay_configured": delay,
        "total_elapsed_s": total_elapsed_s,
        "page_intervals_s": page_intervals_s,
        "mode_label": mode_label,
        "page_summary": page_summary,
        "snapshots": [
            {"label": label, "snapshot": snap} for label, snap in snapshots
        ],
    }

    artifact_path = save_test_artifact(
        "f3", f"f3_navegacao_paginacao_{stamp}.json", payload
    )

    return {
        "payload": payload,
        "snapshots": snapshots,
        "mode_label": mode_label,
        "telemetry": telemetry,
        "artifact_path": artifact_path,
    }


class TestF3NavegacaoEPaginacao(unittest.TestCase):
    """Valida navegacao sequencial 1..N, controle de ritmo (--delay) e renovacao organica."""

    LIVE_F3_RESULT: dict[str, Any] | None = None
    f3_result: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if cls.LIVE_F3_RESULT is not None:
            cls.f3_result = cls.LIVE_F3_RESULT
        else:
            cls.f3_result = run_f3_navigation(
                pages=DEFAULT_F3_PAGES, delay=DEFAULT_PAGE_DELAY_SECONDS
            )

    def test_01_sequencia_paginas_e_next_url(self) -> None:
        """Valida sequencia 1..N, next_url, sessao autenticada e ausencia de anti-bot em todas as paginas."""
        payload = self.f3_result["payload"]
        pages_requested = int(payload["pages_requested"])
        snapshots = payload.get("snapshots", [])

        self.assertEqual(len(snapshots), pages_requested)
        paginas = [int(item["snapshot"]["meta"]["pagina"]) for item in snapshots]
        self.assertEqual(
            paginas,
            list(range(1, pages_requested + 1)),
            f"Paginas fora de sequencia: {paginas}",
        )

        for item in snapshots:
            label = item["label"]
            meta = item["snapshot"]["meta"]
            pagina = int(meta["pagina"])
            url = str(meta.get("url") or "")

            self.assertIn("/ofertas", url.lower(), f"URL fora de /ofertas em {label}: {url}")
            for marker in BLOCKED_URL_MARKERS:
                self.assertNotIn(
                    marker, url.lower(), f"Bloqueio anti-bot em {label}: {url}"
                )
            self.assertIs(
                meta.get("authenticated"),
                True,
                f"Sessao nao autenticada em {label}",
            )
            raw_detected = meta.get("total_pages_detected")
            detected_total = (
                raw_detected
                if isinstance(raw_detected, int)
                and not isinstance(raw_detected, bool)
                and raw_detected >= 1
                else None
            )
            has_more_pages = pagina < pages_requested and (
                detected_total is None or pagina < detected_total
            )
            if has_more_pages:
                next_url = str(meta.get("next_url") or "")
                self.assertIn(
                    f"page={pagina + 1}",
                    next_url,
                    f"next_url invalido na pagina {pagina}: {next_url}",
                )

    def test_02_controle_de_ritmo_e_delay_real(self) -> None:
        """Valida DEFAULT_PAGE_DELAY_SECONDS (2.0s), metadado de delay e intervalos reais entre paginas."""
        self.assertEqual(
            DEFAULT_PAGE_DELAY_SECONDS,
            2.0,
            "Delay padrao do coletor principal deve ser 2.0s.",
        )
        payload = self.f3_result["payload"]
        pages_requested = int(payload["pages_requested"])
        delay_configured = float(payload["delay_configured"])
        intervals = payload.get("page_intervals_s", [])

        for item in payload.get("snapshots", []):
            meta = item["snapshot"]["meta"]
            self.assertEqual(
                float(meta.get("navigation_delay_seconds", -1)),
                delay_configured,
                f"navigation_delay_seconds divergente na pagina {meta.get('pagina')}",
            )

        self.assertEqual(
            len(intervals),
            pages_requested - 1,
            f"Esperado {pages_requested - 1} intervalos, obtidos {len(intervals)}",
        )
        if delay_configured > 0:
            min_expected = delay_configured * 0.9
            for idx, interval in enumerate(intervals, start=1):
                self.assertGreaterEqual(
                    float(interval),
                    min_expected,
                    f"Intervalo P{idx}->P{idx + 1} ({interval}s) abaixo do delay configurado ({delay_configured}s).",
                )

    def test_03_renovacao_organica_e_abrangencia_multipagina(self) -> None:
        """Valida grade completa e >= 50% de renovacao de anuncios organicos por pagina."""
        payload = self.f3_result["payload"]
        seen_organic: set[str] = set()

        for item in payload.get("snapshots", []):
            snap = item["snapshot"]
            meta = snap["meta"]
            cards = snap["cards"]
            pagina = int(meta["pagina"])

            self.assertEqual(len(cards), int(meta["total_cards"]))
            if meta.get("grid_items_count"):
                self.assertEqual(int(meta["total_cards"]), int(meta["grid_items_count"]))

            organic_cards = [c for c in cards if not c.get("patrocinado")]
            sponsored_count = sum(1 for c in cards if c.get("patrocinado"))
            self.assertGreaterEqual(len(organic_cards), MIN_ORGANIC_PER_PAGE)
            self.assertLessEqual(len(organic_cards), MAX_ORGANIC_PER_PAGE)
            self.assertEqual(sponsored_count % 3, 0)

            organic_ids = [
                extract_id_anuncio(normalize_text(c.get("href")))
                for c in organic_cards
            ]
            organic_ids = [aid for aid in organic_ids if aid]
            new_ids = [aid for aid in organic_ids if aid not in seen_organic]
            self.assertGreaterEqual(
                len(new_ids),
                len(organic_ids) * 0.5,
                f"Pagina {pagina} trouxe poucos organicos ineditos ({len(new_ids)}/{len(organic_ids)}).",
            )
            seen_organic.update(organic_ids)

    def test_04_artefato_f3_salvo_e_integro(self) -> None:
        """Confirma persistencia do artefato JSON da Feature 3 em data/tests/f3/."""
        payload = self.f3_result["payload"]
        artifact_path = Path(self.f3_result["artifact_path"])
        self.assertTrue(artifact_path.exists(), f"Artefato F3 nao encontrado: {artifact_path}")

        saved = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertEqual(saved.get("pages_requested"), payload["pages_requested"])
        self.assertEqual(saved.get("delay_configured"), payload["delay_configured"])
        self.assertEqual(saved.get("page_intervals_s"), payload["page_intervals_s"])
        self.assertEqual(len(saved.get("snapshots", [])), int(payload["pages_requested"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
