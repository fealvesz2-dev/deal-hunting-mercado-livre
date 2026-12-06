#!/usr/bin/env python3
"""Teste da Feature 1: Conexao Chrome MCP (--autoConnect) e sessao autenticada em /ofertas."""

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

OFERTAS_URL = "https://www.mercadolivre.com.br/ofertas#nav-header"
REQUIRED_MCP_TOOLS = ("new_page", "navigate_page", "evaluate_script", "close_page")


def run_f1_live_probe() -> dict[str, Any]:
    """Executa a sondagem ao vivo da Feature 1 usando exatamente o cliente MCP de producao."""
    extract_fn = load_extract_script(REPO_ROOT)
    t_start = time.perf_counter()

    tools: list[str] = []
    page_id: int | None = None
    tab_closed = False
    blocked = False
    url_now = ""
    snapshot: dict[str, Any] = {}

    t0 = time.perf_counter()
    with ChromeDevToolsMcpClient(auto_connect=True) as client:
        t_connect_s = round(time.perf_counter() - t0, 3)

        tools = client.list_tools()

        t_page0 = time.perf_counter()
        page_id = client.new_page(OFERTAS_URL)
        t_new_page_s = round(time.perf_counter() - t_page0, 3)

        keep_tab_open = False
        try:
            t_eval0 = time.perf_counter()
            snapshot = client.evaluate_script(
                page_id, extract_fn, wait_for_stable_dom=True
            )
            t_eval_s = round(time.perf_counter() - t_eval0, 3)

            url_now = str(snapshot.get("meta", {}).get("url") or "")
            blocked = any(m in url_now.lower() for m in BLOCKED_URL_MARKERS)
            if blocked:
                keep_tab_open = True
        finally:
            if not keep_tab_open and page_id is not None:
                try:
                    client.close_page(page_id)
                    tab_closed = True
                except Exception:
                    tab_closed = False

    t_total_s = round(time.perf_counter() - t_start, 3)
    executed_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")

    payload: dict[str, Any] = {
        "feature": "F1_conexao_mcp_e_sessao_autenticada",
        "executed_at": executed_at,
        "target_url": OFERTAS_URL,
        "tools": tools,
        "page_id": page_id,
        "tab_closed": tab_closed,
        "blocked": blocked,
        "timings": {
            "t_connect_s": t_connect_s,
            "t_new_page_s": t_new_page_s,
            "t_eval_s": t_eval_s,
            "t_total_s": t_total_s,
        },
        "snapshot": snapshot,
    }

    artifact_path = save_test_artifact(
        "f1", f"f1_conexao_mcp_{stamp}.json", payload
    )

    if blocked:
        raise AntiBotChallengeError(1, url_now)

    return {
        "payload": payload,
        "artifact_path": artifact_path,
    }


def build_f1_result_from_session(
    telemetry: dict[str, Any], first_snapshot: dict[str, Any]
) -> dict[str, Any]:
    """Constroi o artefato e resultado da F1 a partir da telemetria de uma sessao compartilhada."""
    executed_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")

    payload: dict[str, Any] = {
        "feature": "F1_conexao_mcp_e_sessao_autenticada",
        "source": "cascade_shared_session",
        "executed_at": executed_at,
        "target_url": telemetry.get("target_url", OFERTAS_URL),
        "tools": telemetry.get("tools", []),
        "page_id": telemetry.get("page_id"),
        "tab_closed": bool(telemetry.get("tab_closed")),
        "blocked": bool(telemetry.get("blocked")),
        "timings": telemetry.get("timings", {}),
        "snapshot": first_snapshot,
    }

    artifact_path = save_test_artifact(
        "f1", f"f1_conexao_mcp_{stamp}.json", payload
    )

    return {
        "payload": payload,
        "artifact_path": artifact_path,
    }


class TestF1ConexaoMcpESessaoAutenticada(unittest.TestCase):
    """Valida conexao Chrome MCP (--autoConnect), ferramentas, abertura de /ofertas e sessao autenticada."""

    LIVE_F1_RESULT: dict[str, Any] | None = None
    f1_result: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if cls.LIVE_F1_RESULT is not None:
            cls.f1_result = cls.LIVE_F1_RESULT
        else:
            cls.f1_result = run_f1_live_probe()

    def test_01_mcp_handshake_e_ferramentas_obrigatorias(self) -> None:
        """Garante handshake MCP e presenca das ferramentas obrigatorias de navegacao."""
        payload = self.f1_result["payload"]
        tools = payload.get("tools", [])
        self.assertIsInstance(tools, list)
        self.assertGreater(len(tools), 0, "Nenhuma ferramenta MCP retornada pelo servidor.")
        for required_tool in REQUIRED_MCP_TOOLS:
            self.assertIn(
                required_tool,
                tools,
                f"Ferramenta MCP obrigatoria ausente: {required_tool}",
            )

    def test_02_abertura_aba_ofertas_e_sem_antibot(self) -> None:
        """Valida abertura da aba em /ofertas, titulo da pagina e ausencia de bloqueio anti-bot."""
        payload = self.f1_result["payload"]
        page_id = payload.get("page_id")
        self.assertIsInstance(page_id, int, f"page_id invalido: {page_id!r}")

        meta = payload.get("snapshot", {}).get("meta", {})
        url = str(meta.get("url") or "")
        title = str(meta.get("title") or "")

        self.assertIn("/ofertas", url.lower(), f"URL fora de /ofertas: {url}")
        self.assertIn("ofertas", title.lower(), f"Titulo inesperado: {title}")
        for marker in BLOCKED_URL_MARKERS:
            self.assertNotIn(
                marker,
                url.lower(),
                f"Bloqueio anti-bot detectado na Feature 1: {url}",
            )

    def test_03_sessao_autenticada_confirmada(self) -> None:
        """Confirma que a sessao do Chrome anexado esta autenticada no Mercado Livre."""
        meta = self.f1_result["payload"].get("snapshot", {}).get("meta", {})
        self.assertIn("authenticated", meta, "Campo 'authenticated' ausente em meta.")
        self.assertTrue(
            meta["authenticated"],
            "Sessao nao autenticada detectada no Chrome anexado via --autoConnect.",
        )

    def test_04_fechamento_aba_e_artefato_salvo(self) -> None:
        """Confirma fechamento limpo da aba de teste e persistencia do artefato JSON em data/tests/f1/."""
        payload = self.f1_result["payload"]
        self.assertTrue(
            payload.get("tab_closed"),
            "A aba aberta no Chrome nao foi fechada ao concluir a Feature 1.",
        )

        artifact_path = Path(self.f1_result["artifact_path"])
        self.assertTrue(
            artifact_path.exists(),
            f"Artefato de teste nao encontrado: {artifact_path}",
        )
        saved = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertIn("tools", saved)
        self.assertIn("meta", saved.get("snapshot", {}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
