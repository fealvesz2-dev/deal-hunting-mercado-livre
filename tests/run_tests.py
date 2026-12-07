#!/usr/bin/env python3
"""Runner visual da suite de testes especifica para /ofertas (ao vivo no Chrome por padrao)."""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
import time
import unittest
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"

for path_item in (TESTS_DIR, SCRIPTS_DIR):
    if str(path_item) not in sys.path:
        sys.path.insert(0, str(path_item))

from collect_ofertas import (  # noqa: E402
    AntiBotChallengeError,
    BLOCKED_URL_MARKERS,
    DEFAULT_PAGE_DELAY_SECONDS,
)
from mcp_chrome_client import ChromeDevToolsMcpClient  # noqa: E402
from process_ofertas import (  # noqa: E402
    clean_link_anuncio,
    extract_id_anuncio,
    load_raw_snapshot,
    normalize_text,
    parse_money,
    pick_random_sample,
)
from test_f1_conexao_mcp import (  # noqa: E402
    TestF1ConexaoMcpESessaoAutenticada,
    build_f1_result_from_session,
    run_f1_live_probe,
)
from test_f2_extracao_dom import (  # noqa: E402
    TestF2ExtracaoDom,
    run_f2_dom_extraction,
)
from test_f3_navegacao_paginacao import (  # noqa: E402
    TestF3NavegacaoEPaginacao,
    run_f3_navigation,
)
from test_f4_persistencia_raw import (  # noqa: E402
    TestF4PersistenciaRaw,
    run_f4_raw_persistence,
)
from test_f5_processamento_csv import (  # noqa: E402
    TestF5ProcessamentoCsv,
    run_f5_csv_processing,
)
from test_f6_e2e_auditoria import (  # noqa: E402
    TestF6E2EAuditoria,
    compute_default_sample_size,
    run_f6_e2e_audit,
)
from test_f7_retry_degradada import (  # noqa: E402
    TestF7RetryPaginaDegradada,
    run_f7_retry_validation,
)
from test_f8_paginacao_dinamica import (  # noqa: E402
    TestF8PaginacaoDinamica,
    run_f8_pagination_validation,
)
from test_f9_validacao_pdp import (  # noqa: E402
    DEFAULT_LIVE_PDP_SAMPLE,
    TestF9ValidacaoPdp,
    run_f9_pdp_validation,
)
from test_ofertas_navegacao import (  # noqa: E402
    MAX_ORGANIC_PER_PAGE,
    MIN_ORGANIC_PER_PAGE,
    TestOfertasNavegacaoEAbrangencia,
    discover_latest_batch,
)


class VisualTestResult(unittest.TestResult):
    """Coleta status individual de cada caso de teste para exibicao visual."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[dict[str, str]] = []

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        self.records.append(
            {
                "name": test.id().split(".")[-1],
                "doc": (test.shortDescription() or "").strip(),
                "status": "OK",
                "detail": "",
            }
        )

    def addFailure(self, test: unittest.TestCase, err: Any) -> None:
        super().addFailure(test, err)
        self.records.append(
            {
                "name": test.id().split(".")[-1],
                "doc": (test.shortDescription() or "").strip(),
                "status": "FALHA",
                "detail": str(err[1]),
            }
        )

    def addError(self, test: unittest.TestCase, err: Any) -> None:
        super().addError(test, err)
        self.records.append(
            {
                "name": test.id().split(".")[-1],
                "doc": (test.shortDescription() or "").strip(),
                "status": "ERRO",
                "detail": str(err[1]),
            }
        )


def configure_stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def print_line(char: str = "=", width: int = 88) -> None:
    print(char * width)


def print_page_progress(page_num: int, total_pages: int, snap: dict[str, Any]) -> None:
    """Exibe progresso por pagina durante a execucao ao vivo do coletor principal."""
    meta = snap.get("meta", {})
    org = meta.get("organic_cards", "-")
    pat = meta.get("sponsored_cards", "-")
    grid = meta.get("grid_items_count", "-")
    auth = meta.get("authenticated", "-")
    total = meta.get("total_cards", len(snap.get("cards", [])))
    print(
        f"  [Pag {page_num:02d}/{total_pages:02d}] {total:>2} cards ({org} org + {pat} pat) | "
        f"grid={grid} | auth={auth} | OK"
    )


def analyze_snapshots(
    snapshots: list[tuple[str, dict[str, Any]]]
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, str]]]]:
    """Calcula metricas de abrangencia por pagina e organiza linhas para amostragem."""
    ordered = sorted(
        snapshots, key=lambda item: int(item[1].get("meta", {}).get("pagina", 0))
    )

    seen_organic: set[str] = set()
    page_stats: list[dict[str, Any]] = []
    by_page: dict[str, list[dict[str, str]]] = {}

    for label, snap in ordered:
        meta = snap.get("meta", {})
        cards = snap.get("cards", [])
        pagina = int(meta.get("pagina", 0))
        url = str(meta.get("url") or "")
        blocked = any(m in url.lower() for m in BLOCKED_URL_MARKERS)

        organic_cards = [c for c in cards if not c.get("patrocinado")]
        sponsored_cards = [c for c in cards if c.get("patrocinado")]

        organic_ids = [extract_id_anuncio(normalize_text(c.get("href"))) for c in organic_cards]
        organic_ids = [aid for aid in organic_ids if aid]
        new_organic = sum(1 for aid in organic_ids if aid not in seen_organic)
        seen_organic.update(organic_ids)

        grid_count = meta.get("grid_items_count")
        coverage_ok = (
            MIN_ORGANIC_PER_PAGE <= len(organic_cards) <= MAX_ORGANIC_PER_PAGE
        ) and (grid_count is None or int(grid_count) == len(cards))

        page_stats.append(
            {
                "pagina": pagina,
                "label": label,
                "total": len(cards),
                "organicos": len(organic_cards),
                "patrocinados": len(sponsored_cards),
                "ineditos_org": new_organic,
                "antibot": "BLOQ" if blocked else "LIMPO",
                "status": "100% OK" if (not blocked and coverage_ok) else "REVISAR",
            }
        )

        page_key = str(pagina)
        page_rows: list[dict[str, str]] = []
        for card in cards:
            href = normalize_text(card.get("href"))
            valor_para = parse_money(card.get("valor_para"))
            page_rows.append(
                {
                    "pagina": page_key,
                    "posicao": str(card.get("posicao") or ""),
                    "id_anuncio": extract_id_anuncio(href),
                    "produto": normalize_text(card.get("produto")),
                    "valor_para": f"{valor_para:.2f}" if valor_para is not None else "",
                    "patrocinado": "true" if card.get("patrocinado") else "false",
                    "link_anuncio": clean_link_anuncio(href),
                }
            )
        by_page[page_key] = page_rows

    return page_stats, by_page


def print_antibot_error(exc: AntiBotChallengeError, stage_label: str = "/OFERTAS") -> None:
    """Exibe diagnostico padronizado quando o Mercado Livre solicita login ou desafio humano."""
    print()
    print_line("=")
    if exc.is_logged_in:
        print(f"  TESTE {stage_label} [BLOQUEADO - VERIFICACAO HUMANA EM CONTA AUTENTICADA]")
        print_line("=")
        print(f"  Pagina afetada : {exc.page_num}")
        print(f"  URL retornada  : {exc.url}")
        print("  Diagnostico    : Sua sessao ESTA autenticada (/logged), mas o Mercado Livre")
        print("                   ativou verificacao humana por ritmo/volume de acessos (rate limit).")
        print("  Acao sugerida  : A aba foi mantida aberta no Chrome para voce concluir a")
        print("                   verificacao manualmente e depois rodar com ritmo menor:")
        print("                   `python tests/run_tests.py --pages 3 --sample 3 --delay 3.5`")
    else:
        print(f"  TESTE {stage_label} [BLOQUEADO - LOGIN OU VERIFICACAO NECESSARIA]")
        print_line("=")
        print(f"  Pagina afetada : {exc.page_num}")
        print(f"  URL retornada  : {exc.url}")
        print("  Diagnostico    : O Mercado Livre solicitou login ou verificacao humana.")
        print("  Acao sugerida  : A aba foi mantida aberta no Chrome para voce autenticar/")
        print("                   concluir a verificacao manualmente e tentar novamente.")
    print_line("=")


def print_mcp_connection_error(exc: Exception, stage_label: str = "/OFERTAS") -> None:
    """Exibe diagnostico padronizado para falha de conexao MCP / Chrome."""
    print()
    print_line("=")
    print(f"  TESTE {stage_label} [FALHA DE CONEXAO MCP / CHROME]")
    print_line("=")
    print(f"  Erro: {exc}")
    print("  Verifique se o Google Chrome esta aberto, com remote debugging ativo em")
    print("  `chrome://inspect/#remote-debugging`, e clique em 'Permitir' no popup do Chrome.")
    print_line("=")


def print_f1_report(
    f1_data: dict[str, Any], result: VisualTestResult, elapsed: float
) -> None:
    """Exibe relatorio visual da Feature 1 (Conexao MCP e Sessao Autenticada)."""
    passed = result.testsRun - len(result.failures) - len(result.errors)
    overall_status = "APROVADO" if result.wasSuccessful() else "REPROVADO"
    payload = f1_data["payload"]
    meta = payload.get("snapshot", {}).get("meta", {})
    timings = payload.get("timings", {})
    tools = payload.get("tools", [])

    print()
    print_line("=")
    print("  FEATURE 1 (F1) - CONEXAO CHROME MCP E SESSAO AUTENTICADA")
    print_line("=")
    print(
        f"  Status F1    : [{overall_status}]  "
        f"({passed}/{result.testsRun} testes aprovados em {elapsed:.2f}s)"
    )
    print(f"  Artefato     : {f1_data['artifact_path']}")
    print_line("-")

    print("\n[CHECKLIST F1]")
    for rec in result.records:
        tag = "[OK]   " if rec["status"] == "OK" else f"[{rec['status']}]"
        print(f"  {tag} {rec['name']}")
        if rec["doc"]:
            print(f"           -> {rec['doc']}")
        if rec["detail"]:
            print(f"           ! Detalhe: {rec['detail']}")

    print("\n[DETALHES DA SESSAO AO VIVO]")
    print(f"  MCP Tools    : {len(tools)} disponiveis ({', '.join(tools[:6])}{'...' if len(tools) > 6 else ''})")
    print(f"  Page ID      : {payload.get('page_id')} (aba fechada={payload.get('tab_closed')})")
    print(f"  URL          : {meta.get('url', '')}")
    print(f"  Titulo       : {meta.get('title', '')}")
    print(f"  Autenticado  : {meta.get('authenticated')}")
    print(
        f"  Tempos (s)   : connect={timings.get('t_connect_s', '-')} | "
        f"new_page={timings.get('t_new_page_s', '-')} | "
        f"eval={timings.get('t_eval_s', '-')} | "
        f"total={timings.get('t_total_s', '-')}"
    )
    print_line("=")


def run_f1_stage() -> tuple[dict[str, Any], VisualTestResult, float] | None:
    """Executa F1 ao vivo com tratamento padronizado de erros; retorna None em caso de bloqueio/conexao."""
    t0 = time.perf_counter()
    try:
        f1_data = run_f1_live_probe()
    except AntiBotChallengeError as exc:
        print_antibot_error(exc, stage_label="F1 (MCP / SESSAO)")
        return None
    except Exception as exc:
        print_mcp_connection_error(exc, stage_label="F1 (MCP / SESSAO)")
        return None

    TestF1ConexaoMcpESessaoAutenticada.LIVE_F1_RESULT = f1_data
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(
        TestF1ConexaoMcpESessaoAutenticada
    )
    result = VisualTestResult()
    suite.run(result)
    elapsed = time.perf_counter() - t0
    return f1_data, result, elapsed


def print_f2_report(
    f2_data: dict[str, Any], result: VisualTestResult, elapsed: float
) -> None:
    """Exibe relatorio visual da Feature 2 (Extracao DOM da Pagina /ofertas)."""
    passed = result.testsRun - len(result.failures) - len(result.errors)
    overall_status = "APROVADO" if result.wasSuccessful() else "REPROVADO"
    payload = f2_data["payload"]
    meta = payload.get("snapshot", {}).get("meta", {})
    fill = payload.get("field_fill_counts", {})

    print()
    print_line("=")
    print("  FEATURE 2 (F2) - EXTRACAO DOM DA PAGINA (/OFERTAS)")
    print_line("=")
    print(
        f"  Status F2    : [{overall_status}]  "
        f"({passed}/{result.testsRun} testes aprovados em {elapsed:.2f}s)"
    )
    print(f"  Origem       : {payload.get('source')} (t_extract={payload.get('t_extract_s')}s)")
    print(f"  Artefato     : {f2_data['artifact_path']}")
    print_line("-")

    print("\n[CHECKLIST F2]")
    for rec in result.records:
        tag = "[OK]   " if rec["status"] == "OK" else f"[{rec['status']}]"
        print(f"  {tag} {rec['name']}")
        if rec["doc"]:
            print(f"           -> {rec['doc']}")
        if rec["detail"]:
            print(f"           ! Detalhe: {rec['detail']}")

    total_cards = meta.get("total_cards", 0)
    print("\n[RESUMO DA EXTRACAO DOM (PAGINA 1)]")
    print(
        f"  Grade        : total={total_cards} | grid={meta.get('grid_items_count')} | "
        f"organicos={meta.get('organic_cards')} | patrocinados={meta.get('sponsored_cards')}"
    )
    print(
        f"  Campos Core  : valor_de={fill.get('valor_de', 0)}/{total_cards} | "
        f"desconto_raw={fill.get('desconto_raw', 0)}/{total_cards} | "
        f"parcelamento_raw={fill.get('parcelamento_raw', 0)}/{total_cards}"
    )
    print(
        f"                 frete_raw={fill.get('frete_raw', 0)}/{total_cards} | "
        f"review_raw={fill.get('review_raw', 0)}/{total_cards}"
    )
    print(
        f"  Outros       : vendedor={fill.get('vendedor', 0)}/{total_cards} | "
        f"selo_oferta={fill.get('selo_oferta', 0)}/{total_cards} | "
        f"cupom_raw={fill.get('cupom_raw', 0)}/{total_cards}"
    )
    print_line("=")


def run_f2_stage(
    existing_snapshot: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], VisualTestResult, float] | None:
    """Executa F2 (reaproveitando snapshot da F1 ou ao vivo isolado)."""
    t0 = time.perf_counter()
    try:
        f2_data = run_f2_dom_extraction(existing_snapshot=existing_snapshot)
    except AntiBotChallengeError as exc:
        print_antibot_error(exc, stage_label="F2 (EXTRACAO DOM)")
        return None
    except Exception as exc:
        print_mcp_connection_error(exc, stage_label="F2 (EXTRACAO DOM)")
        return None

    TestF2ExtracaoDom.LIVE_F2_RESULT = f2_data
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestF2ExtracaoDom)
    result = VisualTestResult()
    suite.run(result)
    elapsed = time.perf_counter() - t0
    return f2_data, result, elapsed


def print_f3_report(
    f3_data: dict[str, Any], result: VisualTestResult, elapsed: float
) -> None:
    """Exibe relatorio visual da Feature 3 (Navegacao Multi-Pagina e Controle de Ritmo)."""
    passed = result.testsRun - len(result.failures) - len(result.errors)
    overall_status = "APROVADO" if result.wasSuccessful() else "REPROVADO"
    payload = f3_data["payload"]
    intervals = payload.get("page_intervals_s", [])
    intervals_str = ", ".join(
        f"P{i}->P{i + 1}={v}s" for i, v in enumerate(intervals, start=1)
    ) or "-"

    print()
    print_line("=")
    print("  FEATURE 3 (F3) - NAVEGACAO MULTI-PAGINA E CONTROLE DE RITMO")
    print_line("=")
    print(
        f"  Status F3    : [{overall_status}]  "
        f"({passed}/{result.testsRun} testes aprovados em {elapsed:.2f}s)"
    )
    print(
        f"  Parametros   : paginas={payload.get('pages_requested')} | "
        f"delay={payload.get('delay_configured')}s | total_coleta={payload.get('total_elapsed_s')}s"
    )
    print(f"  Intervalos   : {intervals_str}")
    print(f"  Artefato     : {f3_data['artifact_path']}")
    print_line("-")

    print("\n[CHECKLIST F3]")
    for rec in result.records:
        tag = "[OK]   " if rec["status"] == "OK" else f"[{rec['status']}]"
        print(f"  {tag} {rec['name']}")
        if rec["doc"]:
            print(f"           -> {rec['doc']}")
        if rec["detail"]:
            print(f"           ! Detalhe: {rec['detail']}")

    print("\n[RESUMO POR PAGINA (F3)]")
    print("  +-----+-------+-----------+--------------+---------------+--------------+")
    print("  | Pag | Total | Organicos | Patrocinados | Ineditos(Org) | Intervalo(s) |")
    print("  +-----+-------+-----------+--------------+---------------+--------------+")
    for row in payload.get("page_summary", []):
        itv = "-" if row["interval_from_prev_s"] is None else f"{row['interval_from_prev_s']:.3f}"
        print(
            f"  | {row['pagina']:>3} | {row['total_cards']:>5} | {row['organic_cards']:>9} | "
            f"{row['sponsored_cards']:>12} | {row['new_organic_ids']:>13} | {itv:>12} |"
        )
    print("  +-----+-------+-----------+--------------+---------------+--------------+")
    print_line("=")


def run_f3_stage(
    pages: int, delay: float, save_raw: bool = False
) -> tuple[dict[str, Any], VisualTestResult, float] | None:
    """Executa F3 ao vivo (1..N paginas) com tratamento padronizado de erros."""
    t0 = time.perf_counter()
    try:
        f3_data = run_f3_navigation(
            pages=pages,
            delay=delay,
            save_raw=save_raw,
            on_page_collected=print_page_progress,
        )
    except AntiBotChallengeError as exc:
        print_antibot_error(exc, stage_label="F3 (NAVEGACAO MULTI-PAGINA)")
        return None
    except Exception as exc:
        print_mcp_connection_error(exc, stage_label="F3 (NAVEGACAO MULTI-PAGINA)")
        return None

    TestF3NavegacaoEPaginacao.LIVE_F3_RESULT = f3_data
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestF3NavegacaoEPaginacao)
    result = VisualTestResult()
    suite.run(result)
    elapsed = time.perf_counter() - t0
    return f3_data, result, elapsed


def print_f4_report(
    f4_data: dict[str, Any], result: VisualTestResult, elapsed: float
) -> None:
    """Exibe relatorio visual da Feature 4 (Persistencia Imutavel em data/raw/)."""
    passed = result.testsRun - len(result.failures) - len(result.errors)
    overall_status = "APROVADO" if result.wasSuccessful() else "REPROVADO"
    payload = f4_data["payload"]
    imm = payload.get("immutability", {})

    print()
    print_line("=")
    print("  FEATURE 4 (F4) - PERSISTENCIA IMUTAVEL EM DATA/RAW")
    print_line("=")
    print(
        f"  Status F4    : [{overall_status}]  "
        f"({passed}/{result.testsRun} testes aprovados em {elapsed:.2f}s)"
    )
    print(f"  Origem       : {payload.get('source')} (save_raw={payload.get('save_raw_used')})")
    print(f"  Artefato     : {f4_data['artifact_path']}")
    print_line("-")

    print("\n[CHECKLIST F4]")
    for rec in result.records:
        tag = "[OK]   " if rec["status"] == "OK" else f"[{rec['status']}]"
        print(f"  {tag} {rec['name']}")
        if rec["doc"]:
            print(f"           -> {rec['doc']}")
        if rec["detail"]:
            print(f"           ! Detalhe: {rec['detail']}")

    print("\n[ARQUIVOS VALIDADOS (F4)]")
    print("  +-----+----------------------------------------+-------+------------+---------+")
    print("  | Pag | Arquivo                                | Cards | Tam (KB)   | Status  |")
    print("  +-----+----------------------------------------+-------+------------+---------+")
    for item in payload.get("files_validated", []):
        fname = str(item.get("filename") or "")
        if len(fname) > 38:
            fname = fname[:35] + "..."
        kb = int(item.get("size_bytes", 0)) / 1024.0
        st = "OK" if item.get("cards_reloaded") == item.get("cards_expected") else "REVISAR"
        print(
            f"  | {int(item.get('pagina', 0)):>3} | {fname:<38} | "
            f"{int(item.get('cards_reloaded', 0)):>5} | {kb:>10.1f} | {st:<7} |"
        )
    print("  +-----+----------------------------------------+-------+------------+---------+")

    print("\n[IMUTABILIDADE]")
    print(f"  Sobrescrita bloqueada (FileExistsError) : {imm.get('overwrite_blocked')}")
    print(f"  SHA-256 preservado apos tentativa       : {imm.get('sha256_preserved')}")
    print(f"  Alvo de sonda                           : {imm.get('target_file')}")
    print("\n[CONFERENCIA MANUAL RAPIDA (F4)]")
    print("  1. Confirme em `data/raw/` que nenhum snapshot real foi sobrescrito ou alterado.")
    print("  2. Inspecione o artefato F4 acima para conferir `files_validated` e `sha256_preserved`.")
    print_line("=")


def run_f4_stage(
    existing_snapshots: list[tuple[str, dict[str, Any]]] | None = None,
    save_raw_used: bool = False,
) -> tuple[dict[str, Any], VisualTestResult, float] | None:
    """Executa F4 (isolado offline ou sobre snapshots da cascata F3)."""
    t0 = time.perf_counter()
    try:
        f4_data = run_f4_raw_persistence(
            existing_snapshots=existing_snapshots,
            save_raw_used=save_raw_used,
        )
    except Exception as exc:
        print()
        print_line("=")
        print("  TESTE F4 (PERSISTENCIA RAW) [ERRO]")
        print_line("=")
        print(f"  Erro: {exc}")
        print_line("=")
        return None

    TestF4PersistenciaRaw.LIVE_F4_RESULT = f4_data
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestF4PersistenciaRaw)
    result = VisualTestResult()
    suite.run(result)
    elapsed = time.perf_counter() - t0
    return f4_data, result, elapsed


def print_f5_report(
    f5_data: dict[str, Any], result: VisualTestResult, elapsed: float
) -> None:
    """Exibe relatorio visual da Feature 5 (Processamento e Schema CSV de 19 Colunas)."""
    passed = result.testsRun - len(result.failures) - len(result.errors)
    overall_status = "APROVADO" if result.wasSuccessful() else "REPROVADO"
    payload = f5_data["payload"]
    fill = payload.get("fill_counts", {})
    rows_count = int(payload.get("rows_count", 0))

    print()
    print_line("=")
    print("  FEATURE 5 (F5) - PROCESSAMENTO E SCHEMA CSV (19 COLUNAS)")
    print_line("=")
    print(
        f"  Status F5    : [{overall_status}]  "
        f"({passed}/{result.testsRun} testes aprovados em {elapsed:.2f}s)"
    )
    print(f"  Origem       : {payload.get('source')} ({payload.get('input_files_count')} arquivos)")
    print(f"  CSV Gerado   : {payload.get('output_csv')}")
    print(f"  Artefato     : {f5_data['artifact_path']}")
    print_line("-")

    print("\n[CHECKLIST F5]")
    for rec in result.records:
        tag = "[OK]   " if rec["status"] == "OK" else f"[{rec['status']}]"
        print(f"  {tag} {rec['name']}")
        if rec["doc"]:
            print(f"           -> {rec['doc']}")
        if rec["detail"]:
            print(f"           ! Detalhe: {rec['detail']}")

    print("\n[RESUMO DO PROCESSAMENTO CSV (F5)]")
    print(
        f"  Volumetria   : raw_cards={payload.get('total_raw_cards')} | "
        f"unique_raw={payload.get('unique_raw_ids')} | "
        f"csv_rows={rows_count} | duplicados_csv={payload.get('duplicates_in_csv')}"
    )
    print(
        f"  Contrato     : utf8_bom={payload.get('has_utf8_bom')} | "
        f"colunas={len(payload.get('header', []))} | "
        f"erros_colunas={payload.get('column_count_errors')}"
    )
    print(
        f"  Integridade  : empty_links={payload.get('empty_links')} | "
        f"invalid_links={payload.get('invalid_links')} | "
        f"tracking_err={len(payload.get('tracking_violations', []))} | "
        f"num_err={len(payload.get('numeric_violations', []))} | "
        f"null_lit={len(payload.get('null_literal_violations', []))}"
    )

    print("\n[PREENCHIMENTO COLUNAS CORE]")
    print(
        f"  Obrigatorios : id_anuncio={fill.get('id_anuncio', 0)}/{rows_count} | "
        f"produto={fill.get('produto', 0)}/{rows_count} | "
        f"valor_para={fill.get('valor_para', 0)}/{rows_count} | "
        f"link_anuncio={fill.get('link_anuncio', 0)}/{rows_count}"
    )
    print(
        f"  Opcionais    : valor_de={fill.get('valor_de', 0)}/{rows_count} | "
        f"desconto={fill.get('desconto', 0)}/{rows_count} | "
        f"avaliacao={fill.get('avaliacao', 0)}/{rows_count} | "
        f"qtd_vendida={fill.get('quantidade_vendida', 0)}/{rows_count}"
    )

    sample_rows = payload.get("sample_rows", [])
    if sample_rows:
        print("\n[CONFERENCIA MANUAL RAPIDA (F5)]")
        for idx, item in enumerate(sample_rows, start=1):
            titulo = str(item.get("produto") or "")
            if len(titulo) > 65:
                titulo = titulo[:62] + "..."
            print(
                f"  {idx}. [Pag {item.get('pagina')} | Pos {item.get('posicao')}] "
                f"{item.get('id_anuncio')} | R$ {item.get('valor_para')} | {titulo}"
            )
            print(f"     Link: {item.get('link_anuncio')}")
    print_line("=")


def run_f5_stage(
    input_paths: list[Path] | None = None,
) -> tuple[dict[str, Any], VisualTestResult, float] | None:
    """Executa F5 (isolado offline ou sobre arquivos validados pela F4)."""
    t0 = time.perf_counter()
    try:
        f5_data = run_f5_csv_processing(input_paths=input_paths)
    except Exception as exc:
        print()
        print_line("=")
        print("  TESTE F5 (PROCESSAMENTO CSV) [ERRO]")
        print_line("=")
        print(f"  Erro: {exc}")
        print_line("=")
        return None

    TestF5ProcessamentoCsv.LIVE_F5_RESULT = f5_data
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestF5ProcessamentoCsv)
    result = VisualTestResult()
    suite.run(result)
    elapsed = time.perf_counter() - t0
    return f5_data, result, elapsed


def print_f6_report(
    f6_data: dict[str, Any], result: VisualTestResult, elapsed: float
) -> None:
    """Exibe relatorio visual da Feature 6 (Fluxo E2E e Auditoria Manual)."""
    passed = result.testsRun - len(result.failures) - len(result.errors)
    overall_status = "APROVADO" if result.wasSuccessful() else "REPROVADO"
    payload = f6_data["payload"]
    coverage = payload.get("page_coverage", [])
    mismatches = payload.get("traceability_mismatches", [])
    missing_pages = payload.get("missing_pages", [])

    print()
    print_line("=")
    print("  FEATURE 6 (F6) - FLUXO E2E E AUDITORIA MANUAL")
    print_line("=")
    print(
        f"  Status F6    : [{overall_status}]  "
        f"({passed}/{result.testsRun} testes aprovados em {elapsed:.2f}s)"
    )
    print(
        f"  Origem       : {payload.get('source')} | "
        f"csv_source={payload.get('csv_source')}"
    )
    print(f"  CSV Validado : {payload.get('csv_path')}")
    print(f"  Artefato     : {f6_data['artifact_path']}")
    print_line("-")

    print("\n[CHECKLIST F6]")
    for rec in result.records:
        tag = "[OK]   " if rec["status"] == "OK" else f"[{rec['status']}]"
        print(f"  {tag} {rec['name']}")
        if rec["doc"]:
            print(f"           -> {rec['doc']}")
        if rec["detail"]:
            print(f"           ! Detalhe: {rec['detail']}")

    print("\n[RASTREABILIDADE E2E (RAW -> CSV)]")
    print(
        f"  Volumetria   : raw_cards={payload.get('total_raw_cards')} | "
        f"unique_raw={payload.get('unique_raw_ids')} | "
        f"csv_rows={payload.get('csv_rows_count')}"
    )
    print(
        f"  Equivalencia : divergencias={len(mismatches)} | "
        f"faltando_csv={payload.get('missing_ids_in_csv')} | "
        f"extras_csv={payload.get('extra_ids_in_csv')} | "
        f"paginas_ausentes={missing_pages}"
    )

    print("\n[ABRANGENCIA POR PAGINA (F6)]")
    print("  +-----+-------+-----------+--------------+---------------+----------+----------+---------+")
    print("  | Pag | Total | Organicos | Patrocinados | Ineditos(Org) | Pix(Org) | Anti-bot | Status  |")
    print("  +-----+-------+-----------+--------------+---------------+----------+----------+---------+")
    tot_cards = tot_org = tot_pat = tot_new = tot_pix_org = 0
    all_ok = True
    for st in coverage:
        tot_cards += int(st.get("total_cards", 0))
        tot_org += int(st.get("organic_cards", 0))
        tot_pat += int(st.get("sponsored_cards", 0))
        tot_new += int(st.get("new_organic_ids", 0))
        pix_org = int(st.get("pix_organic_cards", 0))
        tot_pix_org += pix_org
        antibot = "BLOQ" if st.get("blocked") else "LIMPO"
        degraded = bool(st.get("degraded_no_pix"))
        row_ok = (not st.get("blocked")) and bool(st.get("coverage_ok")) and (not degraded)
        if not row_ok:
            all_ok = False
        if degraded:
            status_str = "DEGRAD."
        elif row_ok:
            status_str = "100% OK"
        else:
            status_str = "REVISAR"
        print(
            f"  | {int(st.get('pagina', 0)):>3} | {int(st.get('total_cards', 0)):>5} | "
            f"{int(st.get('organic_cards', 0)):>9} | {int(st.get('sponsored_cards', 0)):>12} | "
            f"{int(st.get('new_organic_ids', 0)):>13} | {pix_org:>8} | {antibot:<8} | {status_str:<7} |"
        )
    print("  +-----+-------+-----------+--------------+---------------+----------+----------+---------+")
    tot_status = "OK" if all_ok else "REVISAR"
    print(
        f"  | TOT | {tot_cards:>5} | {tot_org:>9} | {tot_pat:>12} | "
        f"{tot_new:>13} | {tot_pix_org:>8} | {'LIMPO':<8} | {tot_status:<7} |"
    )
    print("  +-----+-------+-----------+--------------+---------------+----------+----------+---------+")
    degraded_pages = payload.get("degraded_pages", [])
    if degraded_pages:
        print(
            f"  [ALERTA] Paginas degradadas (fallback sem preco 'no Pix' nos organicos): {degraded_pages}"
        )

    audit_sample = payload.get("audit_sample", [])
    sample_mode_label = (
        "3% dos cards" if payload.get("sample_mode") == "auto_3pct" else "manual"
    )
    print(
        f"\n[AMOSTRA ARBITRARIA PARA AUDITORIA MANUAL ({len(audit_sample)} anuncios do CSV | modo={sample_mode_label})]"
    )
    for idx, item in enumerate(audit_sample, start=1):
        tipo = "PATROCINADO" if item.get("patrocinado") == "true" else "ORGANICO"
        match_lbl = "OK" if item.get("raw_match") else "DIVERGENTE"
        titulo = str(item.get("produto") or "")
        if len(titulo) > 70:
            titulo = titulo[:67] + "..."
        pag = int(item["pagina"]) if str(item.get("pagina", "")).isdigit() else 0
        pos = int(item["posicao"]) if str(item.get("posicao", "")).isdigit() else 0
        print(
            f"  {idx:>2}. [Pag {pag:02d} | Pos {pos:02d}] "
            f"{item.get('id_anuncio')} | R$ {item.get('valor_para')} | {tipo} | raw_match={match_lbl}"
        )
        print(f"      Produto: {titulo}")
        print(f"      Link   : {item.get('link_anuncio')}")

    print("\n[SUGESTOES DE AUDITORIA MANUAL]")
    print("  1. Abra os links sorteados acima no Chrome e confira se o titulo e o valor_para batem com o anuncio.")
    print("  2. Verifique se os cards marcados como PATROCINADO realmente exibem 'Patrocinado' na grade.")
    print("  3. Confira na Pagina 1 e na ultima pagina se a contagem de organicos esta entre 45 e 48 (100% da grade exibida).")
    print("  4. Para salvar os snapshots brutos desta rodada ao vivo em data/raw/, rode: `python tests/run_tests.py --save-raw`.")
    print_line("=")


def run_f6_stage(
    raw_paths: list[Path] | None = None,
    csv_path: Path | None = None,
    sample_count: int | None = None,
) -> tuple[dict[str, Any], VisualTestResult, float] | None:
    """Executa F6 (isolado offline ou sobre arquivos validados por F4/F5)."""
    t0 = time.perf_counter()
    try:
        f6_data = run_f6_e2e_audit(
            raw_paths=raw_paths,
            csv_path=csv_path,
            sample_count=sample_count,
        )
    except Exception as exc:
        print()
        print_line("=")
        print("  TESTE F6 (E2E E AUDITORIA) [ERRO]")
        print_line("=")
        print(f"  Erro: {exc}")
        print_line("=")
        return None

    TestF6E2EAuditoria.LIVE_F6_RESULT = f6_data
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestF6E2EAuditoria)
    result = VisualTestResult()
    suite.run(result)
    elapsed = time.perf_counter() - t0
    return f6_data, result, elapsed


def print_f7_report(
    f7_data: dict[str, Any], result: VisualTestResult, elapsed: float
) -> None:
    """Exibe relatorio visual da Feature 7 (Retry Automatico de Paginas Degradadas)."""
    passed = result.testsRun - len(result.failures) - len(result.errors)
    overall_status = "APROVADO" if result.wasSuccessful() else "REPROVADO"
    payload = f7_data["payload"]
    scenarios = payload.get("scenarios", {})
    healthy = scenarios.get("healthy_no_retry", {})
    recover = scenarios.get("degraded_recovers_on_retry", {})
    limits = scenarios.get("max_retries_and_disabled", {})
    antibot = scenarios.get("antibot_during_retry", {})

    print()
    print_line("=")
    print("  FEATURE 7 (F7) - RETRY AUTOMATICO DE PAGINAS DEGRADADAS")
    print_line("=")
    print(
        f"  Status F7    : [{overall_status}]  "
        f"({passed}/{result.testsRun} testes aprovados em {elapsed:.2f}s)"
    )
    print(f"  Origem       : {payload.get('source')}")
    print(f"  Artefato     : {f7_data['artifact_path']}")
    print_line("-")

    print("\n[CHECKLIST F7]")
    for rec in result.records:
        tag = "[OK]   " if rec["status"] == "OK" else f"[{rec['status']}]"
        print(f"  {tag} {rec['name']}")
        if rec["doc"]:
            print(f"           -> {rec['doc']}")
        if rec["detail"]:
            print(f"           ! Detalhe: {rec['detail']}")

    print("\n[CENARIOS DETERMINISTICOS VALIDADOS (F7)]")
    print(
        f"  Saudavel     : retries={healthy.get('retries_used')} | "
        f"pix_org={healthy.get('pix_organic_cards')} | nav={healthy.get('navigate_calls')}"
    )
    print(
        f"  Recuperacao  : retries={recover.get('retries_used')} | "
        f"recovered={recover.get('degraded_recovered')} | "
        f"saved={recover.get('saved_files_count')} (pix_org={recover.get('saved_pix_organic_cards')})"
    )
    print(
        f"  Limites      : exhausted_retries={limits.get('exhausted_retries_used')} "
        f"(recovered={limits.get('exhausted_recovered')}) | "
        f"disabled_retries={limits.get('disabled_retries_used')}"
    )
    print(
        f"  Anti-bot     : raised={antibot.get('raised_antibot')} | "
        f"blocked={antibot.get('telemetry_blocked')} | "
        f"tab_closed={antibot.get('tab_closed')}"
    )

    if payload.get("source") == "cascade_from_f1_f6":
        live_retries = payload.get("live_retries_by_page", {})
        print("\n[TELEMETRIA AO VIVO DE RETRIES]")
        if live_retries:
            for pag, info in live_retries.items():
                print(f"  Pag {pag}: {info}")
        else:
            print("  Nenhuma pagina degradada ocorreu nesta rodada ao vivo.")
    print_line("=")


def run_f7_stage(
    live_retries_by_page: dict[int, Any] | None = None,
) -> tuple[dict[str, Any], VisualTestResult, float] | None:
    """Executa F7 (validacao deterministica de retry de paginas degradadas)."""
    t0 = time.perf_counter()
    try:
        f7_data = run_f7_retry_validation(live_retries_by_page=live_retries_by_page)
    except Exception as exc:
        print()
        print_line("=")
        print("  TESTE F7 (RETRY PAGINA DEGRADADA) [ERRO]")
        print_line("=")
        print(f"  Erro: {exc}")
        print_line("=")
        return None

    TestF7RetryPaginaDegradada.LIVE_F7_RESULT = f7_data
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(
        TestF7RetryPaginaDegradada
    )
    result = VisualTestResult()
    suite.run(result)
    elapsed = time.perf_counter() - t0
    return f7_data, result, elapsed


def print_f8_report(
    f8_data: dict[str, Any], result: VisualTestResult, elapsed: float
) -> None:
    """Exibe relatorio visual da Feature 8 (Descoberta Dinamica de Paginacao)."""
    passed = result.testsRun - len(result.failures) - len(result.errors)
    overall_status = "APROVADO" if result.wasSuccessful() else "REPROVADO"
    payload = f8_data["payload"]
    scenarios = payload.get("scenarios", {})
    dyn = scenarios.get("dynamic_default", {})
    exp = scenarios.get("explicit_override", {})
    cap = scenarios.get("explicit_capped", {})
    fb = scenarios.get("fallback_next_url", {})
    sp = scenarios.get("single_page", {})

    print()
    print_line("=")
    print("  FEATURE 8 (F8) - DESCOBERTA DINAMICA DE PAGINACAO (/OFERTAS)")
    print_line("=")
    print(
        f"  Status F8    : [{overall_status}]  "
        f"({passed}/{result.testsRun} testes aprovados em {elapsed:.2f}s)"
    )
    print(f"  Origem       : {payload.get('source')}")
    print(f"  Artefato     : {f8_data['artifact_path']}")
    print_line("-")

    print("\n[CHECKLIST F8]")
    for rec in result.records:
        tag = "[OK]   " if rec["status"] == "OK" else f"[{rec['status']}]"
        print(f"  {tag} {rec['name']}")
        if rec["doc"]:
            print(f"           -> {rec['doc']}")
        if rec["detail"]:
            print(f"           ! Detalhe: {rec['detail']}")

    print("\n[CENARIOS DETERMINISTICOS VALIDADOS (F8)]")
    print(
        f"  Dinamico     : coletadas={dyn.get('pages_collected')} | "
        f"modo={dyn.get('telemetry', {}).get('pagination_mode')} | "
        f"resumo={(dyn.get('summaries') or ['-'])[0]}"
    )
    print(
        f"  Explicito    : coletadas={exp.get('pages_collected')} | "
        f"modo={exp.get('telemetry', {}).get('pagination_mode')} | "
        f"resumo={(exp.get('summaries') or ['-'])[0]}"
    )
    print(
        f"  Teto (Cap)   : coletadas={cap.get('pages_collected')} | "
        f"capped={cap.get('telemetry', {}).get('pages_capped_to_detected')} | "
        f"resumo={(cap.get('summaries') or ['-'])[0]}"
    )
    print(
        f"  Fallbacks    : next_url={fb.get('pages_collected')} pags | "
        f"single_page={sp.get('pages_collected')} pag"
    )

    if payload.get("source") == "cascade_from_f1_f7":
        live = payload.get("live_pagination", {})
        print("\n[TELEMETRIA AO VIVO DE PAGINACAO]")
        print(f"  Resumo       : {live.get('formatted_summary', '-')}")
        print(
            f"  Detalhes     : total_detectado={live.get('total_pages_detected')} | "
            f"fonte={live.get('pagination_source')} | "
            f"modo={live.get('pagination_mode')} | "
            f"coletadas={live.get('pages_collected')}/{live.get('pages_planned')}"
        )
    print_line("=")


def run_f8_stage(
    live_telemetry: dict[str, Any] | None = None,
    live_first_snapshot: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], VisualTestResult, float] | None:
    """Executa F8 (validacao deterministica de paginacao dinamica + telemetria ao vivo)."""
    t0 = time.perf_counter()
    try:
        f8_data = run_f8_pagination_validation(
            live_telemetry=live_telemetry,
            live_first_snapshot=live_first_snapshot,
        )
    except Exception as exc:
        print()
        print_line("=")
        print("  TESTE F8 (PAGINACAO DINAMICA) [ERRO]")
        print_line("=")
        print(f"  Erro: {exc}")
        print_line("=")
        return None

    TestF8PaginacaoDinamica.LIVE_F8_RESULT = f8_data
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestF8PaginacaoDinamica)
    result = VisualTestResult()
    suite.run(result)
    elapsed = time.perf_counter() - t0
    return f8_data, result, elapsed


def print_f9_report(
    f9_data: dict[str, Any], result: VisualTestResult, elapsed: float
) -> None:
    """Exibe relatorio visual da Feature 9 (Validacao e Correcao na Pagina do Produto / PDP)."""
    passed = result.testsRun - len(result.failures) - len(result.errors)
    overall_status = "APROVADO" if result.wasSuccessful() else "REPROVADO"
    payload = f9_data["payload"]
    scenarios = payload.get("scenarios", {})
    js_dom = scenarios.get("js_dom_fixtures", {}).get("active", {}).get("result", {})
    div = scenarios.get("reconcile_divergent", {})
    cents = scenarios.get("reconcile_hidden_cents_only", {})
    shared = scenarios.get("shared_session_production", {})

    print()
    print_line("=")
    print("  FEATURE 9 (F9) - VALIDACAO E CORRECAO NA PAGINA DO PRODUTO (PDP)")
    print_line("=")
    print(
        f"  Status F9    : [{overall_status}]  "
        f"({passed}/{result.testsRun} testes aprovados em {elapsed:.2f}s)"
    )
    print(f"  Origem       : {payload.get('source')}")
    print(f"  Artefato     : {f9_data['artifact_path']}")
    print_line("-")

    print("\n[CHECKLIST F9]")
    for rec in result.records:
        tag = "[OK]   " if rec["status"] == "OK" else f"[{rec['status']}]"
        print(f"  {tag} {rec['name']}")
        if rec["doc"]:
            print(f"           -> {rec['doc']}")
        if rec["detail"]:
            print(f"           ! Detalhe: {rec['detail']}")

    print("\n[CENARIOS DETERMINISTICOS VALIDADOS (F9)]")
    print(
        f"  Extrator JS  : offers={len(js_dom.get('pdp', {}).get('buybox_offers', []))} | "
        f"pix_para={js_dom.get('pdp', {}).get('buybox_offers', [{}])[-1].get('valor_para')} | "
        f"auth={js_dom.get('meta', {}).get('authenticated')}"
    )
    print(
        f"  Reconciliacao: divergente={div.get('status')} ({len(div.get('changes', []))} campos) | "
        f"centavos={cents.get('status')} (selo={cents.get('updated', {}).get('selo_oferta')})"
    )
    print(
        f"  Sessao Unica : client_creations={shared.get('client_creations')} | "
        f"new_page={len(shared.get('new_page_calls', []))} | "
        f"navs={len(shared.get('navigate_calls', []))} | "
        f"close={shared.get('close_calls')}"
    )

    if payload.get("source") == "cascade_live_pdp":
        live = payload.get("live_pdp") or {}
        cols_summary = ", ".join(
            f"{k}={v}" for k, v in sorted((live.get("changes_by_column") or {}).items())
        ) or "nenhuma divergencia"
        print("\n[VALIDACAO PDP AO VIVO (SESSAO UNICA)]")
        print(
            f"  Resumo       : visitados={live.get('visited')}/{live.get('total_unique')} | "
            f"integros={live.get('intact')} | corrigidos={live.get('corrected_rows')} | "
            f"indisponiveis={live.get('unavailable')}"
        )
        print(f"  Colunas corr.: {cols_summary}")
        print(f"  CSV Sonda    : {live.get('output_csv', '-')}")
        for rec in live.get("corrected_records", []):
            print(
                f"  - {rec.get('id_anuncio')} (Pag {rec.get('pagina')} Pos {rec.get('posicao')}): "
                + "; ".join(
                    f"{c['campo']}: {c['antes']!r} -> {c['depois']!r}"
                    for c in rec.get("changes", [])
                )
            )
    print_line("=")


def run_f9_stage(
    live_input_paths: list[Path] | None = None,
    mcp_client: ChromeDevToolsMcpClient | None = None,
    pdp_delay: float = DEFAULT_PAGE_DELAY_SECONDS,
    pdp_sample: int = DEFAULT_LIVE_PDP_SAMPLE,
) -> tuple[dict[str, Any], VisualTestResult, float] | None:
    """Executa F9 (cenarios deterministicos e, quando em cascata ao vivo, amostra real de PDPs)."""
    t0 = time.perf_counter()
    try:
        f9_data = run_f9_pdp_validation(
            live_input_paths=live_input_paths,
            mcp_client=mcp_client,
            pdp_delay=pdp_delay,
            pdp_sample=pdp_sample,
        )
    except Exception as exc:
        print()
        print_line("=")
        print("  TESTE F9 (VALIDACAO PDP) [ERRO]")
        print_line("=")
        print(f"  Erro: {exc}")
        print_line("=")
        return None

    TestF9ValidacaoPdp.LIVE_F9_RESULT = f9_data
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestF9ValidacaoPdp)
    result = VisualTestResult()
    suite.run(result)
    elapsed = time.perf_counter() - t0
    return f9_data, result, elapsed


def run_f1_validation_from_session(
    telemetry: dict[str, Any], first_snapshot: dict[str, Any]
) -> tuple[dict[str, Any], VisualTestResult, float]:
    """Executa a suite da F1 sobre a telemetria e snapshot P1 de uma sessao compartilhada."""
    t0 = time.perf_counter()
    f1_data = build_f1_result_from_session(telemetry, first_snapshot)
    TestF1ConexaoMcpESessaoAutenticada.LIVE_F1_RESULT = f1_data
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(
        TestF1ConexaoMcpESessaoAutenticada
    )
    result = VisualTestResult()
    suite.run(result)
    elapsed = time.perf_counter() - t0
    return f1_data, result, elapsed


def run_shared_f1_to_f3_cascade(
    pages: int,
    delay: float,
    save_raw: bool,
    mcp_client: ChromeDevToolsMcpClient | None = None,
) -> tuple[
    tuple[dict[str, Any], VisualTestResult, float],
    tuple[dict[str, Any], VisualTestResult, float],
    tuple[dict[str, Any], VisualTestResult, float],
] | None:
    """Executa 1 unica sessao de producao e valida F1 -> F2 -> F3 em cascata fail-fast."""
    print(
        f"\n[SESSAO UNICA] Executando coletor principal (1..{pages}, delay={delay:.1f}s) "
        "para validar cascata F1 -> F2 -> F3..."
    )
    print("(Se o Chrome pedir permissao de depuracao remota, clique em 'Permitir' apenas 1 vez.)\n")

    t0_f3 = time.perf_counter()
    try:
        f3_data = run_f3_navigation(
            pages=pages,
            delay=delay,
            save_raw=save_raw,
            on_page_collected=print_page_progress,
            mcp_client=mcp_client,
        )
    except AntiBotChallengeError as exc:
        print_antibot_error(exc, stage_label="CASCATA (SESSAO UNICA)")
        return None
    except Exception as exc:
        print_mcp_connection_error(exc, stage_label="CASCATA (SESSAO UNICA)")
        return None

    first_snapshot = f3_data["snapshots"][0][1]
    telemetry = f3_data["telemetry"]

    print("\n[CASCATA 1/3 - F1] Validando Conexao Chrome MCP e Sessao Autenticada...")
    f1_outcome = run_f1_validation_from_session(telemetry, first_snapshot)
    f1_data, f1_result, _ = f1_outcome
    if not f1_result.wasSuccessful():
        print_f1_report(*f1_outcome)
        print("\n[CASCATA INTERROMPIDA] F2 e F3 puladas porque a Feature 1 falhou (fail-fast).")
        return None

    print("[CASCATA 2/3 - F2] F1 aprovada. Validando Extracao DOM da Pagina 1...")
    f2_outcome = run_f2_stage(existing_snapshot=first_snapshot)
    if f2_outcome is None:
        print_f1_report(*f1_outcome)
        print("\n[CASCATA INTERROMPIDA] F3 cancelada devido a falha na Feature 2.")
        return None
    f2_data, f2_result, _ = f2_outcome
    if not f2_result.wasSuccessful():
        print_f1_report(*f1_outcome)
        print_f2_report(*f2_outcome)
        print("\n[CASCATA INTERROMPIDA] F3 pulada porque a Feature 2 falhou (fail-fast).")
        return None

    print("[CASCATA 3/3 - F3] F1+F2 aprovadas. Validando Navegacao Multi-Pagina e Ritmo...")
    TestF3NavegacaoEPaginacao.LIVE_F3_RESULT = f3_data
    suite_f3 = unittest.defaultTestLoader.loadTestsFromTestCase(TestF3NavegacaoEPaginacao)
    result_f3 = VisualTestResult()
    suite_f3.run(result_f3)
    elapsed_f3 = time.perf_counter() - t0_f3
    f3_outcome = (f3_data, result_f3, elapsed_f3)
    if not result_f3.wasSuccessful():
        print_f1_report(*f1_outcome)
        print_f2_report(*f2_outcome)
        print_f3_report(*f3_outcome)
        print("\n[CASCATA INTERROMPIDA] Estagio seguinte pulado porque a Feature 3 falhou (fail-fast).")
        return None

    return f1_outcome, f2_outcome, f3_outcome


def main() -> int:
    configure_stdout()
    parser = argparse.ArgumentParser(
        description="Executa a suite de testes em cascata ou por feature (ao vivo no Chrome por padrao)."
    )
    parser.add_argument(
        "--feature",
        choices=["f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9"],
        default=None,
        help="Executa apenas a feature especificada de forma isolada.",
    )
    parser.add_argument(
        "--upto",
        choices=["f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9"],
        default=None,
        help="Executa a cascata de testes desde F1 ate a feature especificada.",
    )
    parser.add_argument(
        "--pages",
        type=int,
        default=5,
        help="Numero de paginas de /ofertas a navegar no modo ao vivo (padrao: 5).",
    )
    parser.add_argument(
        "--sample",
        type=int,
        default=None,
        help="Quantidade de anuncios na amostra arbitraria (padrao: 3%% dos cards explorados).",
    )
    parser.add_argument(
        "--pdp-sample",
        type=int,
        default=DEFAULT_LIVE_PDP_SAMPLE,
        help=f"Quantidade de anuncios reais a validar na PDP ao vivo na cascata F9 (padrao: {DEFAULT_LIVE_PDP_SAMPLE}).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_PAGE_DELAY_SECONDS,
        help=f"Pausa em segundos entre paginas no modo ao vivo (padrao: {DEFAULT_PAGE_DELAY_SECONDS:.1f}).",
    )
    parser.add_argument(
        "--save-raw",
        action="store_true",
        help="Salva os snapshots da rodada ao vivo em data/raw/ (sem sobrescrever).",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Revalida o lote mais recente ja salvo em data/raw/ sem abrir o Chrome.",
    )
    parser.add_argument(
        "--glob",
        default=None,
        help="Implica --offline usando um padrao glob especifico em data/raw/.",
    )
    args = parser.parse_args()

    if args.pdp_sample < 1:
        parser.error("--pdp-sample deve ser >= 1.")

    if args.glob:
        os.environ["ML_TEST_RAW_GLOB"] = args.glob
        args.offline = True

    start = time.perf_counter()

    if args.feature == "f1" or args.upto == "f1":
        print("\n[F1] Executando Feature 1: Conexao Chrome MCP (--autoConnect) e Sessao Autenticada...")
        print("(Se o Chrome pedir permissao de depuracao remota, clique em 'Permitir'.)")
        f1_outcome = run_f1_stage()
        if f1_outcome is None:
            return 1
        f1_data, f1_result, f1_elapsed = f1_outcome
        print_f1_report(f1_data, f1_result, f1_elapsed)
        return 0 if f1_result.wasSuccessful() else 1

    if args.feature == "f2":
        print("\n[F2] Executando Feature 2 isolada: Extracao DOM da Pagina (/ofertas)...")
        print("(Se o Chrome pedir permissao de depuracao remota, clique em 'Permitir'.)")
        f2_outcome = run_f2_stage(existing_snapshot=None)
        if f2_outcome is None:
            return 1
        f2_data, f2_result, f2_elapsed = f2_outcome
        print_f2_report(f2_data, f2_result, f2_elapsed)
        return 0 if f2_result.wasSuccessful() else 1

    if args.upto == "f2":
        print("\n[CASCATA 1/2 - F1] Validando Conexao Chrome MCP (--autoConnect) e Sessao Autenticada...")
        print("(Se o Chrome pedir permissao de depuracao remota, clique em 'Permitir'.)")
        f1_outcome = run_f1_stage()
        if f1_outcome is None:
            print("\n[CASCATA INTERROMPIDA] Feature 2 cancelada devido a falha na Feature 1.")
            return 1
        f1_data, f1_result, f1_elapsed = f1_outcome
        print_f1_report(f1_data, f1_result, f1_elapsed)
        if not f1_result.wasSuccessful():
            print("\n[CASCATA INTERROMPIDA] Feature 2 pulada porque a Feature 1 falhou (fail-fast).")
            return 1

        print("\n[CASCATA 2/2 - F2] F1 aprovada. Validando Extracao DOM sobre o snapshot da F1...")
        f2_outcome = run_f2_stage(existing_snapshot=f1_data["payload"]["snapshot"])
        if f2_outcome is None:
            return 1
        f2_data, f2_result, f2_elapsed = f2_outcome
        print_f2_report(f2_data, f2_result, f2_elapsed)
        return 0 if f2_result.wasSuccessful() else 1

    if args.feature == "f3":
        print(f"\n[F3] Executando Feature 3 isolada: Navegacao Multi-Pagina (1..{args.pages}, delay={args.delay:.1f}s)...")
        print("(Se o Chrome pedir permissao de depuracao remota, clique em 'Permitir'.)\n")
        f3_outcome = run_f3_stage(pages=args.pages, delay=args.delay, save_raw=args.save_raw)
        if f3_outcome is None:
            return 1
        f3_data, f3_result, f3_elapsed = f3_outcome
        print_f3_report(f3_data, f3_result, f3_elapsed)
        return 0 if f3_result.wasSuccessful() else 1

    if args.upto == "f3":
        cascade_out = run_shared_f1_to_f3_cascade(
            pages=args.pages, delay=args.delay, save_raw=args.save_raw
        )
        if cascade_out is None:
            return 1
        f1_outcome, f2_outcome, f3_outcome = cascade_out
        print_f1_report(*f1_outcome)
        print_f2_report(*f2_outcome)
        print_f3_report(*f3_outcome)
        return 0

    if args.feature == "f4":
        print("\n[F4] Executando Feature 4 isolada (offline): Persistencia Imutavel em data/raw/...")
        f4_outcome = run_f4_stage(existing_snapshots=None, save_raw_used=False)
        if f4_outcome is None:
            return 1
        f4_data, f4_result, f4_elapsed = f4_outcome
        print_f4_report(f4_data, f4_result, f4_elapsed)
        return 0 if f4_result.wasSuccessful() else 1

    if args.upto == "f4":
        cascade_out = run_shared_f1_to_f3_cascade(
            pages=args.pages, delay=args.delay, save_raw=args.save_raw
        )
        if cascade_out is None:
            return 1
        f1_outcome, f2_outcome, f3_outcome = cascade_out
        f3_data = f3_outcome[0]

        print("[CASCATA 4/4 - F4] F1..F3 aprovadas. Validando Persistencia Imutavel...")
        f4_outcome = run_f4_stage(
            existing_snapshots=f3_data["snapshots"],
            save_raw_used=args.save_raw,
        )
        if f4_outcome is None:
            print_f1_report(*f1_outcome)
            print_f2_report(*f2_outcome)
            print_f3_report(*f3_outcome)
            return 1
        f4_data, f4_result, f4_elapsed = f4_outcome
        print_f1_report(*f1_outcome)
        print_f2_report(*f2_outcome)
        print_f3_report(*f3_outcome)
        print_f4_report(f4_data, f4_result, f4_elapsed)
        return 0 if f4_result.wasSuccessful() else 1

    if args.feature == "f5":
        print("\n[F5] Executando Feature 5 isolada (offline): Processamento e Schema CSV (19 Colunas)...")
        f5_outcome = run_f5_stage(input_paths=None)
        if f5_outcome is None:
            return 1
        f5_data, f5_result, f5_elapsed = f5_outcome
        print_f5_report(f5_data, f5_result, f5_elapsed)
        return 0 if f5_result.wasSuccessful() else 1

    if args.feature == "f6":
        print("\n[F6] Executando Feature 6 isolada (offline): Fluxo E2E e Auditoria Manual...")
        f6_outcome = run_f6_stage(
            raw_paths=None, csv_path=None, sample_count=args.sample
        )
        if f6_outcome is None:
            return 1
        f6_data, f6_result, f6_elapsed = f6_outcome
        print_f6_report(f6_data, f6_result, f6_elapsed)
        return 0 if f6_result.wasSuccessful() else 1

    if args.upto == "f5":
        cascade_out = run_shared_f1_to_f3_cascade(
            pages=args.pages, delay=args.delay, save_raw=args.save_raw
        )
        if cascade_out is None:
            return 1
        f1_outcome, f2_outcome, f3_outcome = cascade_out
        f3_data = f3_outcome[0]

        print("[CASCATA 4/5 - F4] F1..F3 aprovadas. Validando Persistencia Imutavel...")
        f4_outcome = run_f4_stage(
            existing_snapshots=f3_data["snapshots"],
            save_raw_used=args.save_raw,
        )
        if f4_outcome is None or not f4_outcome[1].wasSuccessful():
            print_f1_report(*f1_outcome)
            print_f2_report(*f2_outcome)
            print_f3_report(*f3_outcome)
            if f4_outcome is not None:
                print_f4_report(*f4_outcome)
            print("\n[CASCATA INTERROMPIDA] Feature 5 pulada porque a Feature 4 falhou (fail-fast).")
            return 1

        f4_inputs = [
            Path(item["path"])
            for item in f4_outcome[0]["payload"].get("files_validated", [])
        ]
        print("[CASCATA 5/5 - F5] F1..F4 aprovadas. Validando Processamento e Schema CSV...")
        f5_outcome = run_f5_stage(input_paths=f4_inputs)
        if f5_outcome is None:
            print_f1_report(*f1_outcome)
            print_f2_report(*f2_outcome)
            print_f3_report(*f3_outcome)
            print_f4_report(*f4_outcome)
            return 1
        f5_data, f5_result, f5_elapsed = f5_outcome
        print_f1_report(*f1_outcome)
        print_f2_report(*f2_outcome)
        print_f3_report(*f3_outcome)
        print_f4_report(*f4_outcome)
        print_f5_report(f5_data, f5_result, f5_elapsed)
        return 0 if f5_result.wasSuccessful() else 1

    if args.feature == "f7":
        print("\n[F7] Executando Feature 7 isolada (offline): Retry Automatico de Paginas Degradadas...")
        f7_outcome = run_f7_stage(live_retries_by_page=None)
        if f7_outcome is None:
            return 1
        f7_data, f7_result, f7_elapsed = f7_outcome
        print_f7_report(f7_data, f7_result, f7_elapsed)
        return 0 if f7_result.wasSuccessful() else 1

    if args.feature == "f8":
        print("\n[F8] Executando Feature 8 isolada (offline): Descoberta Dinamica de Paginacao...")
        f8_outcome = run_f8_stage(live_telemetry=None, live_first_snapshot=None)
        if f8_outcome is None:
            return 1
        f8_data, f8_result, f8_elapsed = f8_outcome
        print_f8_report(f8_data, f8_result, f8_elapsed)
        return 0 if f8_result.wasSuccessful() else 1

    if args.feature == "f9":
        print("\n[F9] Executando Feature 9 isolada (offline): Validacao e Correcao na Pagina do Produto (PDP)...")
        f9_outcome = run_f9_stage(live_input_paths=None, mcp_client=None)
        if f9_outcome is None:
            return 1
        f9_data, f9_result, f9_elapsed = f9_outcome
        print_f9_report(f9_data, f9_result, f9_elapsed)
        return 0 if f9_result.wasSuccessful() else 1

    f1_summary: tuple[dict[str, Any], VisualTestResult, float] | None = None
    f2_summary: tuple[dict[str, Any], VisualTestResult, float] | None = None
    f3_summary: tuple[dict[str, Any], VisualTestResult, float] | None = None
    f4_summary: tuple[dict[str, Any], VisualTestResult, float] | None = None
    f5_summary: tuple[dict[str, Any], VisualTestResult, float] | None = None

    if args.offline:
        batch_paths = discover_latest_batch()
        snapshots = [(p.name, load_raw_snapshot(p)) for p in batch_paths]
        mode_label = (
            f"OFFLINE (lote salvo: {batch_paths[0].name} .. {batch_paths[-1].name}, "
            f"{len(batch_paths)} paginas)"
        )
        TestOfertasNavegacaoEAbrangencia.LIVE_SNAPSHOTS = None
    else:
        if args.upto == "f6":
            total_stages = 6
        elif args.upto == "f7":
            total_stages = 7
        elif args.upto == "f8":
            total_stages = 8
        else:
            total_stages = 9

        try:
            mcp_cm: contextlib.AbstractContextManager[ChromeDevToolsMcpClient | None] = (
                ChromeDevToolsMcpClient(auto_connect=True)
                if total_stages == 9
                else contextlib.nullcontext(None)
            )
            with mcp_cm as shared_mcp_client:
                cascade_out = run_shared_f1_to_f3_cascade(
                    pages=args.pages,
                    delay=args.delay,
                    save_raw=args.save_raw,
                    mcp_client=shared_mcp_client,
                )
                if cascade_out is None:
                    return 1
                f1_summary, f2_summary, f3_summary = cascade_out
                f3_data = f3_summary[0]

                print(
                    f"[CASCATA 4/{total_stages} - F4] F1..F3 aprovadas. Validando Persistencia Imutavel..."
                )
                f4_summary = run_f4_stage(
                    existing_snapshots=f3_data["snapshots"],
                    save_raw_used=args.save_raw,
                )
                if f4_summary is None:
                    print_f1_report(*f1_summary)
                    print_f2_report(*f2_summary)
                    print_f3_report(*f3_summary)
                    return 1
                if not f4_summary[1].wasSuccessful():
                    print_f1_report(*f1_summary)
                    print_f2_report(*f2_summary)
                    print_f3_report(*f3_summary)
                    print_f4_report(*f4_summary)
                    if total_stages == 6:
                        skipped_label = "Features 5 e 6"
                    elif total_stages == 7:
                        skipped_label = "Features 5, 6 e 7"
                    elif total_stages == 8:
                        skipped_label = "Features 5, 6, 7 e 8"
                    else:
                        skipped_label = "Features 5, 6, 7, 8 e 9"
                    print(
                        f"\n[CASCATA INTERROMPIDA] {skipped_label} puladas porque a Feature 4 falhou (fail-fast)."
                    )
                    return 1

                f4_inputs = [
                    Path(item["path"])
                    for item in f4_summary[0]["payload"].get("files_validated", [])
                ]
                print(
                    f"[CASCATA 5/{total_stages} - F5] F1..F4 aprovadas. Validando Processamento e Schema CSV..."
                )
                f5_summary = run_f5_stage(input_paths=f4_inputs)
                if f5_summary is None:
                    print_f1_report(*f1_summary)
                    print_f2_report(*f2_summary)
                    print_f3_report(*f3_summary)
                    print_f4_report(*f4_summary)
                    return 1
                if not f5_summary[1].wasSuccessful():
                    print_f1_report(*f1_summary)
                    print_f2_report(*f2_summary)
                    print_f3_report(*f3_summary)
                    print_f4_report(*f4_summary)
                    print_f5_report(*f5_summary)
                    if total_stages == 6:
                        skipped_label = "Feature 6 pulada"
                    elif total_stages == 7:
                        skipped_label = "Features 6 e 7 puladas"
                    elif total_stages == 8:
                        skipped_label = "Features 6, 7 e 8 puladas"
                    else:
                        skipped_label = "Features 6, 7, 8 e 9 puladas"
                    print(
                        f"\n[CASCATA INTERROMPIDA] {skipped_label} porque a Feature 5 falhou (fail-fast)."
                    )
                    return 1

                print(
                    f"[CASCATA 6/{total_stages} - F6] F1..F5 aprovadas. Validando Fluxo E2E e Auditoria Manual..."
                )
                f6_summary = run_f6_stage(
                    raw_paths=f4_inputs,
                    csv_path=Path(f5_summary[0]["output_csv"]),
                    sample_count=args.sample,
                )
                if args.upto == "f6":
                    print_f1_report(*f1_summary)
                    print_f2_report(*f2_summary)
                    print_f3_report(*f3_summary)
                    print_f4_report(*f4_summary)
                    print_f5_report(*f5_summary)
                    if f6_summary is None:
                        return 1
                    f6_data, f6_result, f6_elapsed = f6_summary
                    print_f6_report(f6_data, f6_result, f6_elapsed)
                    return 0 if f6_result.wasSuccessful() else 1

                if f6_summary is None or not f6_summary[1].wasSuccessful():
                    print_f1_report(*f1_summary)
                    print_f2_report(*f2_summary)
                    print_f3_report(*f3_summary)
                    print_f4_report(*f4_summary)
                    print_f5_report(*f5_summary)
                    if f6_summary is not None:
                        print_f6_report(*f6_summary)
                    if total_stages == 7:
                        skipped_label = "Feature 7 pulada"
                    elif total_stages == 8:
                        skipped_label = "Features 7 e 8 puladas"
                    else:
                        skipped_label = "Features 7, 8 e 9 puladas"
                    print(
                        f"\n[CASCATA INTERROMPIDA] {skipped_label} porque a Feature 6 falhou (fail-fast)."
                    )
                    return 1

                print(
                    f"[CASCATA 7/{total_stages} - F7] F1..F6 aprovadas. Validando Retry Automatico de Paginas Degradadas..."
                )
                f7_summary = run_f7_stage(
                    live_retries_by_page=f3_data.get("telemetry", {}).get(
                        "degraded_retries_by_page", {}
                    )
                )
                if args.upto == "f7":
                    print_f1_report(*f1_summary)
                    print_f2_report(*f2_summary)
                    print_f3_report(*f3_summary)
                    print_f4_report(*f4_summary)
                    print_f5_report(*f5_summary)
                    print_f6_report(*f6_summary)
                    if f7_summary is None:
                        return 1
                    f7_data, f7_result, f7_elapsed = f7_summary
                    print_f7_report(f7_data, f7_result, f7_elapsed)
                    return 0 if f7_result.wasSuccessful() else 1

                if f7_summary is None or not f7_summary[1].wasSuccessful():
                    print_f1_report(*f1_summary)
                    print_f2_report(*f2_summary)
                    print_f3_report(*f3_summary)
                    print_f4_report(*f4_summary)
                    print_f5_report(*f5_summary)
                    print_f6_report(*f6_summary)
                    if f7_summary is not None:
                        print_f7_report(*f7_summary)
                    skipped_label = (
                        "Feature 8 pulada"
                        if total_stages == 8
                        else "Features 8 e 9 puladas"
                    )
                    print(
                        f"\n[CASCATA INTERROMPIDA] {skipped_label} porque a Feature 7 falhou (fail-fast)."
                    )
                    return 1

                print(
                    f"[CASCATA 8/{total_stages} - F8] F1..F7 aprovadas. Validando Descoberta Dinamica de Paginacao..."
                )
                f8_summary = run_f8_stage(
                    live_telemetry=f3_data.get("telemetry"),
                    live_first_snapshot=f3_data["snapshots"][0][1],
                )
                if args.upto == "f8":
                    print_f1_report(*f1_summary)
                    print_f2_report(*f2_summary)
                    print_f3_report(*f3_summary)
                    print_f4_report(*f4_summary)
                    print_f5_report(*f5_summary)
                    print_f6_report(*f6_summary)
                    print_f7_report(*f7_summary)
                    if f8_summary is None:
                        return 1
                    f8_data, f8_result, f8_elapsed = f8_summary
                    print_f8_report(f8_data, f8_result, f8_elapsed)
                    return 0 if f8_result.wasSuccessful() else 1

                if f8_summary is None or not f8_summary[1].wasSuccessful():
                    print_f1_report(*f1_summary)
                    print_f2_report(*f2_summary)
                    print_f3_report(*f3_summary)
                    print_f4_report(*f4_summary)
                    print_f5_report(*f5_summary)
                    print_f6_report(*f6_summary)
                    print_f7_report(*f7_summary)
                    if f8_summary is not None:
                        print_f8_report(*f8_summary)
                    print(
                        "\n[CASCATA INTERROMPIDA] Feature 9 pulada porque a Feature 8 falhou (fail-fast)."
                    )
                    return 1

                print(
                    f"[CASCATA 9/{total_stages} - F9] F1..F8 aprovadas. Validando e Corrigindo Amostra Real na PDP (Sessao Unica)..."
                )
                f9_summary = run_f9_stage(
                    live_input_paths=f4_inputs,
                    mcp_client=shared_mcp_client,
                    pdp_delay=args.delay,
                    pdp_sample=args.pdp_sample,
                )
                print_f1_report(*f1_summary)
                print_f2_report(*f2_summary)
                print_f3_report(*f3_summary)
                print_f4_report(*f4_summary)
                print_f5_report(*f5_summary)
                print_f6_report(*f6_summary)
                print_f7_report(*f7_summary)
                print_f8_report(*f8_summary)
                if f9_summary is None:
                    return 1
                f9_data, f9_result, f9_elapsed = f9_summary
                print_f9_report(f9_data, f9_result, f9_elapsed)
                return 0 if f9_result.wasSuccessful() else 1
        except Exception as exc:
            print_mcp_connection_error(exc, stage_label="CASCATA (SESSAO UNICA)")
            return 1

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(
        TestOfertasNavegacaoEAbrangencia
    )
    result = VisualTestResult()
    suite.run(result)
    elapsed = time.perf_counter() - start

    if f1_summary is not None:
        print_f1_report(*f1_summary)
    if f2_summary is not None:
        print_f2_report(*f2_summary)
    if f3_summary is not None:
        print_f3_report(*f3_summary)
    if f4_summary is not None:
        print_f4_report(*f4_summary)
    if f5_summary is not None:
        print_f5_report(*f5_summary)

    passed = result.testsRun - len(result.failures) - len(result.errors)
    overall_status = "APROVADO" if result.wasSuccessful() else "REPROVADO"

    print()
    print_line("=")
    print("  COMPROVACAO VISUAL - TESTE DA PAGINA /OFERTAS (deal-hunting-mercado-livre)")
    print_line("=")
    print(f"  Status Geral : [{overall_status}]  ({passed}/{result.testsRun} testes aprovados em {elapsed:.2f}s)")
    print(f"  Modo / Alvo  : {mode_label}")
    print_line("-")

    print("\n[1/4] CHECKLIST DOS TESTES EXECUTADOS")
    for rec in result.records:
        tag = "[OK]   " if rec["status"] == "OK" else f"[{rec['status']}]"
        print(f"  {tag} {rec['name']}")
        if rec["doc"]:
            print(f"           -> {rec['doc']}")
        if rec["detail"]:
            print(f"           ! Detalhe: {rec['detail']}")

    page_stats, by_page = analyze_snapshots(snapshots)
    print("\n[2/4] ABRANGENCIA POR PAGINA (/OFERTAS)")
    print("  +-----+-------+-----------+--------------+---------------+----------+---------+")
    print("  | Pag | Total | Organicos | Patrocinados | Ineditos(Org) | Anti-bot | Status  |")
    print("  +-----+-------+-----------+--------------+---------------+----------+---------+")
    tot_cards = tot_org = tot_pat = tot_new = 0
    for st in page_stats:
        tot_cards += st["total"]
        tot_org += st["organicos"]
        tot_pat += st["patrocinados"]
        tot_new += st["ineditos_org"]
        print(
            f"  | {st['pagina']:>3} | {st['total']:>5} | {st['organicos']:>9} | "
            f"{st['patrocinados']:>12} | {st['ineditos_org']:>13} | {st['antibot']:<8} | {st['status']:<7} |"
        )
    print("  +-----+-------+-----------+--------------+---------------+----------+---------+")
    print(
        f"  | TOT | {tot_cards:>5} | {tot_org:>9} | {tot_pat:>12} | "
        f"{tot_new:>13} | {'LIMPO':<8} | {'OK':<7} |"
    )
    print("  +-----+-------+-----------+--------------+---------------+----------+---------+")

    offline_sample_count = (
        compute_default_sample_size(tot_cards)
        if args.sample is None
        else max(args.sample, 0)
    )
    total_by_page_rows = sum(len(v) for v in by_page.values())
    sample = pick_random_sample(
        by_page, min(offline_sample_count, total_by_page_rows) if by_page else 0
    )
    print(f"\n[3/4] AMOSTRA ARBITRARIA PARA CONFERIMENTO MANUAL ({len(sample)} anuncios sorteados)")
    for idx, item in enumerate(sample, start=1):
        tipo = "PATROCINADO" if item["patrocinado"] == "true" else "ORGANICO"
        titulo = item["produto"]
        if len(titulo) > 74:
            titulo = titulo[:71] + "..."
        print(
            f"  {idx:>2}. [Pag {int(item['pagina']):02d} | Pos {int(item['posicao']):02d}] "
            f"{item['id_anuncio']} | R$ {item['valor_para']} | {tipo}"
        )
        print(f"      Produto: {titulo}")
        print(f"      Link   : {item['link_anuncio']}")

    print("\n[4/4] SUGESTOES DE AUDITORIA MANUAL")
    print("  1. Abra 3 a 5 links acima no Chrome e confira se o titulo e o valor_para batem com o anuncio.")
    print("  2. Verifique se os cards patrocinados marcados acima realmente exibem 'Patrocinado' na grade.")
    print("  3. Confira na Pagina 1 e na ultima pagina se a contagem de organicos esta entre 45 e 48 (100% da grade exibida).")
    print("  4. Para salvar os snapshots brutos desta rodada ao vivo, rode: `python tests/run_tests.py --save-raw`.")
    print_line("=")
    print()

    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
