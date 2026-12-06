#!/usr/bin/env python3
"""Teste da Feature 7: Retry automatico de paginas degradadas (fallback sem preco 'no Pix')."""

from __future__ import annotations

import datetime
import json
import sys
import tempfile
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
    AntiBotChallengeError,
    collect_ofertas_live,
    count_pix_organic_cards,
    is_degraded_pix_page,
)


def _make_snapshot(
    page_num: int,
    pix_organic_count: int,
    sponsored_pix_count: int = 0,
    url: str | None = None,
    pix_label: str = "no Pix",
) -> dict[str, Any]:
    """Cria um snapshot sintetico no formato real de extract_poly_cards.js."""
    organic_total = max(48, pix_organic_count)
    cards: list[dict[str, Any]] = []
    pos = 1

    for idx in range(sponsored_pix_count):
        cards.append(
            {
                "posicao": pos,
                "produto": f"Produto Patrocinado {idx + 1}",
                "href": f"https://www.mercadolivre.com.br/item/p/MLB99{page_num}{idx:02d}",
                "condicao_preco_raw": "no Pix",
                "patrocinado": True,
            }
        )
        pos += 1

    for idx in range(organic_total):
        cond = pix_label if idx < pix_organic_count else None
        cards.append(
            {
                "posicao": pos,
                "produto": f"Produto Organico {idx + 1}",
                "href": f"https://www.mercadolivre.com.br/item/p/MLB10{page_num}{idx:02d}",
                "condicao_preco_raw": cond,
                "patrocinado": False,
            }
        )
        pos += 1

    resolved_url = url or (
        "https://www.mercadolivre.com.br/ofertas#nav-header"
        if page_num == 1
        else f"https://www.mercadolivre.com.br/ofertas?page={page_num}"
    )
    return {
        "meta": {
            "url": resolved_url,
            "title": "Ofertas | MercadoLivre Brasil",
            "pagina": page_num,
            "extracted_at": "2026-12-06T16:00:00",
            "authenticated": True,
            "grid_items_count": len(cards),
            "total_cards": len(cards),
            "organic_cards": organic_total,
            "sponsored_cards": sponsored_pix_count,
            "next_url": f"https://www.mercadolivre.com.br/ofertas?page={page_num + 1}",
        },
        "cards": cards,
    }


class _FakeMcpClient:
    """Mock deterministico de ChromeDevToolsMcpClient para testes offline de retry."""

    def __init__(
        self,
        eval_responses: list[dict[str, Any]],
        nav_responses: list[str] | None = None,
    ) -> None:
        self._eval_responses = list(eval_responses)
        self._nav_responses = list(nav_responses or [])
        self.navigate_calls: list[tuple[int, str]] = []
        self.close_calls: list[int] = []

    def __enter__(self) -> _FakeMcpClient:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    def list_tools(self) -> list[str]:
        return ["new_page", "navigate_page", "evaluate_script", "close_page"]

    def new_page(self, url: str) -> int:
        return 101

    def navigate_page(self, page_id: int, url: str) -> str:
        self.navigate_calls.append((page_id, url))
        if self._nav_responses:
            return self._nav_responses.pop(0)
        return f"Navigated to {url}"

    def evaluate_script(
        self, page_id: int, script_fn: str, wait_for_stable_dom: bool = True
    ) -> dict[str, Any]:
        if len(self._eval_responses) > 1:
            return self._eval_responses.pop(0)
        return dict(self._eval_responses[0])

    def close_page(self, page_id: int) -> None:
        self.close_calls.append(page_id)


def run_f7_retry_validation(
    live_retries_by_page: dict[int, Any] | None = None,
) -> dict[str, Any]:
    """Executa os 5 cenarios deterministicos de retry de pagina degradada e salva artefato F7."""
    # Cenario 1: Helpers puros
    snap_0_org_2_pat = _make_snapshot(1, pix_organic_count=0, sponsored_pix_count=2)
    snap_4_org = _make_snapshot(1, pix_organic_count=4)
    snap_5_org = _make_snapshot(1, pix_organic_count=5, pix_label="  No PIX ")
    snap_empty: dict[str, Any] = {"meta": {"pagina": 1}, "cards": []}

    helpers_res = {
        "degraded_0_org_with_2_sponsored_pix": {
            "count": count_pix_organic_cards(snap_0_org_2_pat),
            "degraded": is_degraded_pix_page(snap_0_org_2_pat),
        },
        "boundary_4_org_pix": {
            "count": count_pix_organic_cards(snap_4_org),
            "degraded": is_degraded_pix_page(snap_4_org),
        },
        "boundary_5_org_pix": {
            "count": count_pix_organic_cards(snap_5_org),
            "degraded": is_degraded_pix_page(snap_5_org),
        },
        "empty_cards": {
            "count": count_pix_organic_cards(snap_empty),
            "degraded": is_degraded_pix_page(snap_empty),
        },
    }

    # Cenario 2: Pagina saudavel sem retry
    healthy_client = _FakeMcpClient(eval_responses=[_make_snapshot(1, pix_organic_count=20)])
    healthy_sleeps: list[float] = []
    healthy_tel: dict[str, Any] = {}
    with (
        patch.object(collect_ofertas, "ChromeDevToolsMcpClient", return_value=healthy_client),
        patch.object(collect_ofertas, "load_extract_script", return_value="() => ({})"),
        patch.object(collect_ofertas.time, "sleep", side_effect=healthy_sleeps.append),
    ):
        healthy_snaps, _ = collect_ofertas_live(
            pages=1,
            delay=2.0,
            save_raw=False,
            telemetry=healthy_tel,
            max_degraded_retries=2,
        )
    healthy_meta = healthy_snaps[0][1]["meta"]
    healthy_res = {
        "retries_used": healthy_meta.get("degraded_retries_used"),
        "degraded_recovered": healthy_meta.get("degraded_recovered"),
        "pix_organic_cards": healthy_meta.get("pix_organic_cards"),
        "navigate_calls": len(healthy_client.navigate_calls),
        "sleep_calls": healthy_sleeps,
        "telemetry_retries": healthy_tel.get("degraded_retries_by_page"),
    }

    # Cenario 3: Pagina degradada recupera no 1o retry e salva apenas o snapshot final
    recover_client = _FakeMcpClient(
        eval_responses=[
            _make_snapshot(1, pix_organic_count=0, sponsored_pix_count=2),
            _make_snapshot(1, pix_organic_count=24, sponsored_pix_count=2),
        ]
    )
    recover_sleeps: list[float] = []
    recover_tel: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        with (
            patch.object(collect_ofertas, "ChromeDevToolsMcpClient", return_value=recover_client),
            patch.object(collect_ofertas, "load_extract_script", return_value="() => ({})"),
            patch.object(collect_ofertas.time, "sleep", side_effect=recover_sleeps.append),
        ):
            rec_snaps, _ = collect_ofertas_live(
                pages=1,
                delay=2.0,
                save_raw=True,
                raw_dir=tmp_path,
                telemetry=recover_tel,
                max_degraded_retries=2,
            )
        saved_files = sorted(tmp_path.glob("*.json"))
        saved_pix = (
            count_pix_organic_cards(json.loads(saved_files[0].read_text(encoding="utf-8")))
            if saved_files
            else -1
        )
    rec_meta = rec_snaps[0][1]["meta"]
    recover_res = {
        "saved_files_count": len(saved_files),
        "saved_pix_organic_cards": saved_pix,
        "retries_used": rec_meta.get("degraded_retries_used"),
        "degraded_recovered": rec_meta.get("degraded_recovered"),
        "navigate_calls": len(recover_client.navigate_calls),
        "navigate_urls": [url for _, url in recover_client.navigate_calls],
        "sleep_calls": recover_sleeps,
        "telemetry_retries": {
            str(k): v for k, v in recover_tel.get("degraded_retries_by_page", {}).items()
        },
    }

    # Cenario 4: Respeita limite max_retries e desativacao com 0
    exhausted_client = _FakeMcpClient(
        eval_responses=[
            _make_snapshot(1, pix_organic_count=0),
            _make_snapshot(1, pix_organic_count=0),
            _make_snapshot(1, pix_organic_count=0),
        ]
    )
    exhausted_sleeps: list[float] = []
    with (
        patch.object(collect_ofertas, "ChromeDevToolsMcpClient", return_value=exhausted_client),
        patch.object(collect_ofertas, "load_extract_script", return_value="() => ({})"),
        patch.object(collect_ofertas.time, "sleep", side_effect=exhausted_sleeps.append),
    ):
        ex_snaps, _ = collect_ofertas_live(
            pages=1, delay=1.5, save_raw=False, max_degraded_retries=2
        )
    ex_meta = ex_snaps[0][1]["meta"]

    disabled_client = _FakeMcpClient(eval_responses=[_make_snapshot(1, pix_organic_count=0)])
    disabled_sleeps: list[float] = []
    with (
        patch.object(collect_ofertas, "ChromeDevToolsMcpClient", return_value=disabled_client),
        patch.object(collect_ofertas, "load_extract_script", return_value="() => ({})"),
        patch.object(collect_ofertas.time, "sleep", side_effect=disabled_sleeps.append),
    ):
        dis_snaps, _ = collect_ofertas_live(
            pages=1, delay=1.5, save_raw=False, max_degraded_retries=0
        )
    dis_meta = dis_snaps[0][1]["meta"]
    limits_res = {
        "exhausted_retries_used": ex_meta.get("degraded_retries_used"),
        "exhausted_recovered": ex_meta.get("degraded_recovered"),
        "exhausted_navigate_calls": len(exhausted_client.navigate_calls),
        "exhausted_sleep_calls": exhausted_sleeps,
        "disabled_retries_used": dis_meta.get("degraded_retries_used"),
        "disabled_navigate_calls": len(disabled_client.navigate_calls),
        "disabled_sleep_calls": disabled_sleeps,
    }

    # Cenario 5: Anti-bot durante retry mantem aba aberta
    antibot_client = _FakeMcpClient(
        eval_responses=[_make_snapshot(1, pix_organic_count=0)],
        nav_responses=["https://www.mercadolivre.com.br/web-risk-verification/logged?go=1"],
    )
    antibot_tel: dict[str, Any] = {}
    raised_antibot = False
    is_logged_in = False
    with (
        patch.object(collect_ofertas, "ChromeDevToolsMcpClient", return_value=antibot_client),
        patch.object(collect_ofertas, "load_extract_script", return_value="() => ({})"),
        patch.object(collect_ofertas.time, "sleep"),
    ):
        try:
            collect_ofertas_live(
                pages=1,
                delay=2.0,
                save_raw=False,
                telemetry=antibot_tel,
                max_degraded_retries=2,
            )
        except AntiBotChallengeError as exc:
            raised_antibot = True
            is_logged_in = exc.is_logged_in

    antibot_res = {
        "raised_antibot": raised_antibot,
        "is_logged_in": is_logged_in,
        "telemetry_blocked": antibot_tel.get("blocked"),
        "tab_closed": len(antibot_client.close_calls) > 0,
    }

    source = (
        "cascade_from_f1_f6" if live_retries_by_page is not None else "offline_isolated"
    )
    live_retries_clean = {
        str(k): v for k, v in (live_retries_by_page or {}).items()
    }
    executed_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")

    payload: dict[str, Any] = {
        "feature": "F7_retry_pagina_degradada",
        "executed_at": executed_at,
        "source": source,
        "live_retries_by_page": live_retries_clean,
        "scenarios": {
            "helpers": helpers_res,
            "healthy_no_retry": healthy_res,
            "degraded_recovers_on_retry": recover_res,
            "max_retries_and_disabled": limits_res,
            "antibot_during_retry": antibot_res,
        },
    }

    artifact_path = save_test_artifact(
        "f7", f"f7_retry_degradada_{stamp}.json", payload
    )

    return {
        "payload": payload,
        "artifact_path": artifact_path,
    }


class TestF7RetryPaginaDegradada(unittest.TestCase):
    """Valida deteccao de pagina degradada e retry automatico em scripts/collect_ofertas.py."""

    LIVE_F7_RESULT: dict[str, Any] | None = None
    f7_result: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if cls.LIVE_F7_RESULT is not None:
            cls.f7_result = cls.LIVE_F7_RESULT
        else:
            cls.f7_result = run_f7_retry_validation()

    def test_01_helpers_deteccao_pix_organicos(self) -> None:
        """Valida contagem exclusiva de Pix organicos e fronteira 4 vs 5 em is_degraded_pix_page."""
        h = self.f7_result["payload"]["scenarios"]["helpers"]
        self.assertEqual(h["degraded_0_org_with_2_sponsored_pix"]["count"], 0)
        self.assertIs(h["degraded_0_org_with_2_sponsored_pix"]["degraded"], True)
        self.assertEqual(h["boundary_4_org_pix"]["count"], 4)
        self.assertIs(h["boundary_4_org_pix"]["degraded"], True)
        self.assertEqual(h["boundary_5_org_pix"]["count"], 5)
        self.assertIs(h["boundary_5_org_pix"]["degraded"], False)
        self.assertEqual(h["empty_cards"]["count"], 0)
        self.assertIs(h["empty_cards"]["degraded"], True)

    def test_02_pagina_saudavel_sem_retry(self) -> None:
        """Confirma que pagina saudavel (pix_org >= 5) nao dispara recarga nem pausa extra."""
        s = self.f7_result["payload"]["scenarios"]["healthy_no_retry"]
        self.assertEqual(s["retries_used"], 0)
        self.assertIs(s["degraded_recovered"], False)
        self.assertEqual(s["pix_organic_cards"], 20)
        self.assertEqual(s["navigate_calls"], 0)
        self.assertEqual(s["sleep_calls"], [])
        self.assertEqual(s["telemetry_retries"], {})

    def test_03_pagina_degradada_recupera_no_retry_e_salva_snapshot_final(self) -> None:
        """Confirma recarga com delay, recuperacao e gravacao apenas do snapshot recuperado."""
        s = self.f7_result["payload"]["scenarios"]["degraded_recovers_on_retry"]
        self.assertEqual(s["retries_used"], 1)
        self.assertIs(s["degraded_recovered"], True)
        self.assertEqual(s["navigate_calls"], 1)
        self.assertEqual(s["sleep_calls"], [2.0])
        self.assertEqual(s["saved_files_count"], 1)
        self.assertEqual(s["saved_pix_organic_cards"], 24)
        self.assertEqual(
            s["telemetry_retries"],
            {"1": {"retries": 1, "pix_organic_cards": 24, "recovered": True}},
        )

    def test_04_respeita_limite_max_retries_e_desativacao_zero(self) -> None:
        """Confirma parada exata em max_degraded_retries=2 e desativacao total com 0."""
        s = self.f7_result["payload"]["scenarios"]["max_retries_and_disabled"]
        self.assertEqual(s["exhausted_retries_used"], 2)
        self.assertIs(s["exhausted_recovered"], False)
        self.assertEqual(s["exhausted_navigate_calls"], 2)
        self.assertEqual(s["exhausted_sleep_calls"], [1.5, 1.5])
        self.assertEqual(s["disabled_retries_used"], 0)
        self.assertEqual(s["disabled_navigate_calls"], 0)
        self.assertEqual(s["disabled_sleep_calls"], [])

    def test_05_antibot_durante_retry_mantem_aba_aberta(self) -> None:
        """Confirma deteccao de /logged durante retry mantendo a aba aberta no Chrome."""
        s = self.f7_result["payload"]["scenarios"]["antibot_during_retry"]
        self.assertIs(s["raised_antibot"], True)
        self.assertIs(s["is_logged_in"], True)
        self.assertIs(s["telemetry_blocked"], True)
        self.assertIs(s["tab_closed"], False)

    def test_06_artefato_f7_salvo_e_integro(self) -> None:
        """Confirma persistencia do artefato JSON da Feature 7 em data/tests/f7/."""
        artifact_path = Path(self.f7_result["artifact_path"])
        self.assertTrue(artifact_path.exists(), f"Artefato F7 nao encontrado: {artifact_path}")
        saved = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertEqual(saved.get("feature"), "F7_retry_pagina_degradada")
        self.assertEqual(
            set(saved.get("scenarios", {}).keys()),
            {
                "helpers",
                "healthy_no_retry",
                "degraded_recovers_on_retry",
                "max_retries_and_disabled",
                "antibot_during_retry",
            },
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
