#!/usr/bin/env python3
"""Teste da Feature 8: Descoberta dinamica de paginacao na raiz de /ofertas."""

from __future__ import annotations

import datetime
import json
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT_LOCAL = TESTS_DIR.parent
SCRIPTS_DIR = REPO_ROOT_LOCAL / "scripts"

for path_item in (TESTS_DIR, SCRIPTS_DIR):
    if str(path_item) not in sys.path:
        sys.path.insert(0, str(path_item))

import collect_ofertas  # noqa: E402
from cascade_context import save_test_artifact  # noqa: E402
from collect_ofertas import (  # noqa: E402
    MAX_DYNAMIC_FALLBACK_PAGES,
    collect_ofertas_live,
    format_pagination_summary,
    resolve_target_pages,
)

VALID_LIVE_PAGINATION_SOURCES = {
    "page_count_label",
    "pagination_buttons",
    "single_page",
}


def _make_paginated_snapshot(
    page_num: int,
    total_pages_detected: int | None,
    pagination_source: str = "pagination_buttons",
    has_next: bool = True,
) -> dict[str, Any]:
    """Cria um snapshot sintetico saudavel no formato real de extract_poly_cards.js."""
    organic_total = 48
    cards: list[dict[str, Any]] = [
        {
            "posicao": idx + 1,
            "produto": f"Produto Pag {page_num} Item {idx + 1}",
            "href": f"https://www.mercadolivre.com.br/item/p/MLB80{page_num}{idx:02d}",
            "condicao_preco_raw": "no Pix" if idx < 20 else None,
            "patrocinado": False,
        }
        for idx in range(organic_total)
    ]
    resolved_url = (
        "https://www.mercadolivre.com.br/ofertas#nav-header"
        if page_num == 1
        else f"https://www.mercadolivre.com.br/ofertas?page={page_num}"
    )
    next_url = (
        f"https://www.mercadolivre.com.br/ofertas?page={page_num + 1}"
        if has_next
        else None
    )
    return {
        "meta": {
            "url": resolved_url,
            "title": "Ofertas | MercadoLivre Brasil",
            "pagina": page_num,
            "extracted_at": "2026-12-06T19:30:00",
            "authenticated": True,
            "grid_items_count": len(cards),
            "total_cards": len(cards),
            "organic_cards": organic_total,
            "sponsored_cards": 0,
            "next_url": next_url,
            "total_pages_detected": total_pages_detected,
            "pagination_source": pagination_source,
        },
        "cards": cards,
    }


class _FakePaginationMcpClient:
    """Mock deterministico de ChromeDevToolsMcpClient para testes de paginacao dinamica."""

    def __init__(self, eval_responses: list[dict[str, Any]]) -> None:
        self._eval_responses = list(eval_responses)
        self.new_page_calls: list[str] = []
        self.navigate_calls: list[tuple[int, str]] = []
        self.close_calls: list[int] = []

    def __enter__(self) -> _FakePaginationMcpClient:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def list_tools(self) -> list[str]:
        return ["new_page", "navigate_page", "evaluate_script", "close_page"]

    def new_page(self, url: str) -> int:
        self.new_page_calls.append(url)
        return 201

    def navigate_page(self, page_id: int, url: str) -> str:
        self.navigate_calls.append((page_id, url))
        return f"Navigated to {url}"

    def evaluate_script(
        self, page_id: int, script_fn: str, wait_for_stable_dom: bool = True
    ) -> dict[str, Any]:
        if len(self._eval_responses) > 1:
            return self._eval_responses.pop(0)
        return dict(self._eval_responses[0])

    def close_page(self, page_id: int) -> None:
        self.close_calls.append(page_id)


def _run_mocked_collection(
    *,
    pages: int | None,
    eval_responses: list[dict[str, Any]],
    delay: float = 1.5,
) -> dict[str, Any]:
    """Executa collect_ofertas_live sob mocks e captura eventos, telemetria e resumos."""
    client = _FakePaginationMcpClient(eval_responses=eval_responses)
    sleeps: list[float] = []
    telemetry: dict[str, Any] = {}
    events: list[str] = []
    summaries: list[str] = []

    def _on_pagination(
        req: int | None,
        det: int | None,
        planned: int | None,
        mode: str,
        capped: bool,
    ) -> None:
        events.append("pagination_detected")
        summaries.append(format_pagination_summary(req, det, planned, mode, capped))

    def _on_page(page_num: int, total_pages: int, snap: dict[str, Any]) -> None:
        events.append(f"page_{page_num}/{total_pages}")

    with (
        patch.object(collect_ofertas, "ChromeDevToolsMcpClient", return_value=client),
        patch.object(collect_ofertas, "load_extract_script", return_value="() => ({})"),
        patch.object(collect_ofertas.time, "sleep", side_effect=sleeps.append),
    ):
        snapshots, mode_label = collect_ofertas_live(
            pages=pages,
            delay=delay,
            save_raw=False,
            on_page_collected=_on_page,
            on_pagination_detected=_on_pagination,
            telemetry=telemetry,
            max_degraded_retries=0,
        )

    return {
        "pages_collected": len(snapshots),
        "collected_page_numbers": [
            int(snap.get("meta", {}).get("pagina", 0)) for _, snap in snapshots
        ],
        "new_page_urls": client.new_page_calls,
        "navigate_urls": [url for _, url in client.navigate_calls],
        "sleep_calls": sleeps,
        "tab_closed": len(client.close_calls) == 1,
        "events": events,
        "summaries": summaries,
        "mode_label": mode_label,
        "telemetry": {
            "pages_requested": telemetry.get("pages_requested"),
            "pagination_mode": telemetry.get("pagination_mode"),
            "total_pages_detected": telemetry.get("total_pages_detected"),
            "pagination_source": telemetry.get("pagination_source"),
            "pages_planned": telemetry.get("pages_planned"),
            "pages_collected": telemetry.get("pages_collected"),
            "pages_capped_to_detected": telemetry.get("pages_capped_to_detected"),
            "stopped_early_no_next_url": telemetry.get("stopped_early_no_next_url"),
        },
    }


def run_f8_pagination_validation(
    live_telemetry: dict[str, Any] | None = None,
    live_first_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Executa validacao deterministica da Feature 8 (+ telemetria ao vivo se em cascata) e salva artefato F8."""
    # Cenario 1: Helpers puros (resolve_target_pages e format_pagination_summary)
    invalid_pages_raised = False
    try:
        resolve_target_pages(0, 20)
    except ValueError:
        invalid_pages_raised = True

    bool_detected: Any = True
    helpers_res = {
        "resolve_dynamic": list(resolve_target_pages(None, 20)),
        "resolve_dynamic_fallback_none": list(resolve_target_pages(None, None)),
        "resolve_dynamic_fallback_bool": list(resolve_target_pages(None, bool_detected)),
        "resolve_dynamic_fallback_zero": list(resolve_target_pages(None, 0)),
        "resolve_explicit": list(resolve_target_pages(3, 20)),
        "resolve_explicit_capped": list(resolve_target_pages(25, 20)),
        "invalid_pages_raised": invalid_pages_raised,
        "summary_partial": format_pagination_summary(3, 20, 3, "explicit", False),
        "summary_dynamic": format_pagination_summary(None, 20, 20, "dynamic", False),
        "summary_capped": format_pagination_summary(25, 20, 20, "explicit_capped", True),
        "summary_unknown_explicit": format_pagination_summary(
            3, None, 3, "explicit", False
        ),
        "summary_unknown_dynamic": format_pagination_summary(
            None, None, None, "dynamic_fallback", False
        ),
    }

    # Cenario 2: Modo dinamico padrao (pages=None) com 4 paginas detectadas
    dynamic_res = _run_mocked_collection(
        pages=None,
        eval_responses=[
            _make_paginated_snapshot(1, 4, "pagination_buttons", has_next=True),
            _make_paginated_snapshot(2, 4, "pagination_buttons", has_next=True),
            _make_paginated_snapshot(3, 4, "pagination_buttons", has_next=True),
            _make_paginated_snapshot(4, 4, "pagination_buttons", has_next=False),
        ],
        delay=1.5,
    )

    # Cenario 3: Override arbitrario menor que total (pages=3 com 20 disponiveis)
    explicit_res = _run_mocked_collection(
        pages=3,
        eval_responses=[
            _make_paginated_snapshot(1, 20, "page_count_label", has_next=True),
            _make_paginated_snapshot(2, 20, "page_count_label", has_next=True),
            _make_paginated_snapshot(3, 20, "page_count_label", has_next=True),
        ],
        delay=1.0,
    )

    # Cenario 4: Teto automatico quando pages > total_pages_detected (pages=25 com 4 disponiveis)
    capped_res = _run_mocked_collection(
        pages=25,
        eval_responses=[
            _make_paginated_snapshot(1, 4, "pagination_buttons", has_next=True),
            _make_paginated_snapshot(2, 4, "pagination_buttons", has_next=True),
            _make_paginated_snapshot(3, 4, "pagination_buttons", has_next=True),
            _make_paginated_snapshot(4, 4, "pagination_buttons", has_next=False),
        ],
        delay=1.0,
    )

    # Cenario 5: Fallback via next_url, pagina unica e parada antecipada sem next_url
    fallback_next_url_res = _run_mocked_collection(
        pages=None,
        eval_responses=[
            _make_paginated_snapshot(1, None, "unknown", has_next=True),
            _make_paginated_snapshot(2, None, "unknown", has_next=True),
            _make_paginated_snapshot(3, None, "unknown", has_next=False),
        ],
        delay=0.5,
    )
    single_page_res = _run_mocked_collection(
        pages=None,
        eval_responses=[
            _make_paginated_snapshot(1, 1, "single_page", has_next=False),
        ],
        delay=0.5,
    )
    early_stop_res = _run_mocked_collection(
        pages=5,
        eval_responses=[
            _make_paginated_snapshot(1, 5, "pagination_buttons", has_next=True),
            _make_paginated_snapshot(2, 5, "pagination_buttons", has_next=False),
        ],
        delay=0.5,
    )

    source = (
        "cascade_from_f1_f7"
        if live_telemetry is not None or live_first_snapshot is not None
        else "offline_isolated"
    )
    live_info: dict[str, Any] = {}
    if source == "cascade_from_f1_f7":
        live_meta = (live_first_snapshot or {}).get("meta", {})
        live_tel = live_telemetry or {}
        det_total = live_tel.get("total_pages_detected")
        if det_total is None:
            det_total = live_meta.get("total_pages_detected")
        pag_source = live_tel.get("pagination_source") or live_meta.get("pagination_source")
        req_pages = live_tel.get("pages_requested")
        planned_pages = live_tel.get("pages_planned")
        pag_mode = str(live_tel.get("pagination_mode") or live_meta.get("pagination_mode") or "")
        was_capped = bool(live_tel.get("pages_capped_to_detected", False))
        live_info = {
            "url_p1": live_meta.get("url"),
            "total_pages_detected": det_total,
            "pagination_source": pag_source,
            "pagination_mode": pag_mode,
            "pages_requested": req_pages,
            "pages_planned": planned_pages,
            "pages_collected": live_tel.get("pages_collected"),
            "pages_capped_to_detected": was_capped,
            "stopped_early_no_next_url": bool(
                live_tel.get("stopped_early_no_next_url", False)
            ),
            "formatted_summary": format_pagination_summary(
                req_pages, det_total, planned_pages, pag_mode or "explicit", was_capped
            ),
        }

    executed_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")

    payload: dict[str, Any] = {
        "feature": "F8_paginacao_dinamica",
        "executed_at": executed_at,
        "source": source,
        "live_pagination": live_info,
        "scenarios": {
            "helpers": helpers_res,
            "dynamic_default": dynamic_res,
            "explicit_override": explicit_res,
            "explicit_capped": capped_res,
            "fallback_next_url": fallback_next_url_res,
            "single_page": single_page_res,
            "early_stop_no_next_url": early_stop_res,
        },
    }

    artifact_path = save_test_artifact(
        "f8", f"f8_paginacao_dinamica_{stamp}.json", payload
    )

    return {
        "payload": payload,
        "artifact_path": artifact_path,
    }


class TestF8PaginacaoDinamica(unittest.TestCase):
    """Valida descoberta dinamica de paginacao, override arbitrario, teto, fallback e resumo pre-navegacao."""

    LIVE_F8_RESULT: dict[str, Any] | None = None
    f8_result: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if cls.LIVE_F8_RESULT is not None:
            cls.f8_result = cls.LIVE_F8_RESULT
        else:
            cls.f8_result = run_f8_pagination_validation()

    def test_01_helpers_resolve_e_format_paginacao(self) -> None:
        """Valida resolve_target_pages e format_pagination_summary para todos os modos e fronteiras."""
        h = self.f8_result["payload"]["scenarios"]["helpers"]
        self.assertEqual(h["resolve_dynamic"], [20, "dynamic", False])
        self.assertEqual(h["resolve_dynamic_fallback_none"], [None, "dynamic_fallback", False])
        self.assertEqual(h["resolve_dynamic_fallback_bool"], [None, "dynamic_fallback", False])
        self.assertEqual(h["resolve_dynamic_fallback_zero"], [None, "dynamic_fallback", False])
        self.assertEqual(h["resolve_explicit"], [3, "explicit", False])
        self.assertEqual(h["resolve_explicit_capped"], [20, "explicit_capped", True])
        self.assertIs(h["invalid_pages_raised"], True)

        self.assertEqual(
            h["summary_partial"],
            "Paginacao /ofertas: 20 paginas disponiveis | Navegando 03/20 paginas.",
        )
        self.assertEqual(
            h["summary_dynamic"],
            "Paginacao /ofertas: 20 paginas disponiveis | Navegando 20/20 paginas.",
        )
        self.assertEqual(
            h["summary_capped"],
            "Paginacao /ofertas: 20 paginas disponiveis | Navegando 20/20 paginas "
            "(solicitado: 25, limitado ao total disponivel).",
        )
        self.assertEqual(
            h["summary_unknown_explicit"],
            "Paginacao /ofertas: total nao detectado | Navegando 03/? paginas.",
        )
        self.assertIn("via next_url", h["summary_unknown_dynamic"])
        self.assertIn(str(MAX_DYNAMIC_FALLBACK_PAGES), h["summary_unknown_dynamic"])

    def test_02_modo_dinamico_padrao_coleta_todas_paginas_e_notifica_antes(self) -> None:
        """Confirma que pages=None coleta 1..total_pages_detected e notifica resumo antes da navegacao."""
        s = self.f8_result["payload"]["scenarios"]["dynamic_default"]
        tel = s["telemetry"]
        self.assertEqual(s["pages_collected"], 4)
        self.assertEqual(s["collected_page_numbers"], [1, 2, 3, 4])
        self.assertEqual(
            s["new_page_urls"],
            ["https://www.mercadolivre.com.br/ofertas#nav-header"],
        )
        self.assertEqual(
            s["navigate_urls"],
            [
                "https://www.mercadolivre.com.br/ofertas?page=2",
                "https://www.mercadolivre.com.br/ofertas?page=3",
                "https://www.mercadolivre.com.br/ofertas?page=4",
            ],
        )
        self.assertEqual(s["sleep_calls"], [1.5, 1.5, 1.5])
        self.assertIs(s["tab_closed"], True)
        self.assertEqual(
            s["events"],
            ["pagination_detected", "page_1/4", "page_2/4", "page_3/4", "page_4/4"],
        )
        self.assertEqual(
            s["summaries"],
            ["Paginacao /ofertas: 4 paginas disponiveis | Navegando 04/04 paginas."],
        )
        self.assertIn("4 paginas", s["mode_label"])
        self.assertIn("modo=dynamic", s["mode_label"])
        self.assertEqual(tel["pagination_mode"], "dynamic")
        self.assertEqual(tel["total_pages_detected"], 4)
        self.assertEqual(tel["pagination_source"], "pagination_buttons")
        self.assertEqual(tel["pages_planned"], 4)
        self.assertEqual(tel["pages_collected"], 4)
        self.assertIs(tel["pages_capped_to_detected"], False)
        self.assertIs(tel["stopped_early_no_next_url"], False)

    def test_03_override_arbitrario_menor_que_total_preserva_relacao(self) -> None:
        """Confirma que --pages 3 coleta apenas 3 paginas e exibe relacao 03/20 paginas antes da navegacao."""
        s = self.f8_result["payload"]["scenarios"]["explicit_override"]
        tel = s["telemetry"]
        self.assertEqual(s["pages_collected"], 3)
        self.assertEqual(s["collected_page_numbers"], [1, 2, 3])
        self.assertEqual(len(s["navigate_urls"]), 2)
        self.assertEqual(
            s["events"],
            ["pagination_detected", "page_1/3", "page_2/3", "page_3/3"],
        )
        self.assertEqual(
            s["summaries"],
            ["Paginacao /ofertas: 20 paginas disponiveis | Navegando 03/20 paginas."],
        )
        self.assertEqual(tel["pagination_mode"], "explicit")
        self.assertEqual(tel["total_pages_detected"], 20)
        self.assertEqual(tel["pages_requested"], 3)
        self.assertEqual(tel["pages_planned"], 3)
        self.assertEqual(tel["pages_collected"], 3)
        self.assertIs(tel["pages_capped_to_detected"], False)

    def test_04_teto_automatico_quando_pages_excede_total_disponivel(self) -> None:
        """Confirma limite automatico min(N, total_pages_detected) e aviso quando N > total."""
        s = self.f8_result["payload"]["scenarios"]["explicit_capped"]
        tel = s["telemetry"]
        self.assertEqual(s["pages_collected"], 4)
        self.assertEqual(s["collected_page_numbers"], [1, 2, 3, 4])
        self.assertEqual(
            s["events"],
            ["pagination_detected", "page_1/4", "page_2/4", "page_3/4", "page_4/4"],
        )
        self.assertEqual(
            s["summaries"],
            [
                "Paginacao /ofertas: 4 paginas disponiveis | Navegando 04/04 paginas "
                "(solicitado: 25, limitado ao total disponivel)."
            ],
        )
        self.assertEqual(tel["pagination_mode"], "explicit_capped")
        self.assertEqual(tel["pages_requested"], 25)
        self.assertEqual(tel["total_pages_detected"], 4)
        self.assertEqual(tel["pages_planned"], 4)
        self.assertEqual(tel["pages_collected"], 4)
        self.assertIs(tel["pages_capped_to_detected"], True)

    def test_05_fallback_next_url_pagina_unica_e_parada_antecipada(self) -> None:
        """Valida fallback via next_url quando total=None, pagina unica e parada antecipada sem next_url."""
        fb = self.f8_result["payload"]["scenarios"]["fallback_next_url"]
        self.assertEqual(fb["pages_collected"], 3)
        self.assertEqual(fb["collected_page_numbers"], [1, 2, 3])
        self.assertEqual(fb["telemetry"]["pagination_mode"], "dynamic_fallback")
        self.assertIsNone(fb["telemetry"]["total_pages_detected"])
        self.assertIsNone(fb["telemetry"]["pages_planned"])
        self.assertIs(fb["telemetry"]["stopped_early_no_next_url"], True)

        sp = self.f8_result["payload"]["scenarios"]["single_page"]
        self.assertEqual(sp["pages_collected"], 1)
        self.assertEqual(sp["navigate_urls"], [])
        self.assertEqual(sp["sleep_calls"], [])
        self.assertEqual(sp["telemetry"]["total_pages_detected"], 1)
        self.assertEqual(sp["telemetry"]["pagination_source"], "single_page")
        self.assertIs(sp["telemetry"]["stopped_early_no_next_url"], False)

        es = self.f8_result["payload"]["scenarios"]["early_stop_no_next_url"]
        self.assertEqual(es["pages_collected"], 2)
        self.assertEqual(es["collected_page_numbers"], [1, 2])
        self.assertIs(es["telemetry"]["stopped_early_no_next_url"], True)

    def test_06_integracao_cascata_ao_vivo_e_artefato_f8(self) -> None:
        """Valida persistencia do artefato F8 e, em cascata ao vivo, deteccao real de paginacao em /ofertas."""
        payload = self.f8_result["payload"]
        artifact_path = Path(self.f8_result["artifact_path"])
        self.assertTrue(
            artifact_path.exists(), f"Artefato F8 nao encontrado: {artifact_path}"
        )
        saved = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertEqual(saved.get("feature"), "F8_paginacao_dinamica")
        self.assertEqual(
            set(saved.get("scenarios", {}).keys()),
            {
                "helpers",
                "dynamic_default",
                "explicit_override",
                "explicit_capped",
                "fallback_next_url",
                "single_page",
                "early_stop_no_next_url",
            },
        )

        if payload.get("source") == "cascade_from_f1_f7":
            live = payload.get("live_pagination", {})
            det = live.get("total_pages_detected")
            self.assertIsInstance(
                det, int, f"total_pages_detected ao vivo deve ser int, obtido: {det!r}"
            )
            assert isinstance(det, int)
            self.assertGreaterEqual(det, 1)
            self.assertIn(
                live.get("pagination_source"),
                VALID_LIVE_PAGINATION_SOURCES,
                f"pagination_source inesperado ao vivo: {live.get('pagination_source')!r}",
            )
            self.assertEqual(
                live.get("pages_collected"),
                live.get("pages_planned"),
                f"pages_collected != pages_planned ao vivo: {live}",
            )
            self.assertIn(
                f"/{det:02d} paginas",
                str(live.get("formatted_summary") or ""),
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
