#!/usr/bin/env python3
"""Coletor principal de ofertas do Mercado Livre (/ofertas) via Chrome MCP (--autoConnect)."""

from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from mcp_chrome_client import (  # noqa: E402
    ChromeDevToolsMcpClient,
    McpClientError,
    load_extract_script,
)
from process_ofertas import normalize_text, process_snapshots  # noqa: E402
from validate_ofertas_pdp import validate_and_process_snapshots  # noqa: E402

DEFAULT_PAGE_DELAY_SECONDS = 2.0
DEFAULT_DEGRADED_RETRIES = 2
MIN_PIX_ORGANIC_PER_PAGE = 5
MAX_DYNAMIC_FALLBACK_PAGES = 50
BLOCKED_URL_MARKERS = (
    "/captcha/",
    "web-risk-verification",
    "/gz/account-verification",
)


class AntiBotChallengeError(McpClientError):
    """Indica redirecionamento para desafio humano / anti-bot do Mercado Livre."""

    def __init__(self, page_num: int, url: str) -> None:
        self.page_num = page_num
        self.url = url
        self.is_logged_in = "/logged" in url.lower()
        super().__init__(f"Bloqueio anti-bot/CAPTCHA detectado na pagina {page_num}: {url}")


def save_raw_snapshot(
    snap: dict[str, Any], raw_dir: Path, stamp: str, page_num: int
) -> Path:
    """Salva snapshot JSON bruto em raw_dir sem permitir sobrescrita de arquivos existentes."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    out_file = raw_dir / f"ofertas_ml_{stamp}_p{page_num:02d}.json"
    if out_file.exists():
        raise FileExistsError(
            f"Recusado sobrescrever snapshot existente em data/raw/: {out_file.name}"
        )
    out_file.write_text(
        json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out_file


def count_pix_organic_cards(snap: dict[str, Any]) -> int:
    """Conta quantos cards organicos do snapshot trazem condicao_preco_raw == 'no pix'."""
    cards = snap.get("cards", [])
    return sum(
        1
        for card in cards
        if not card.get("patrocinado")
        and normalize_text(card.get("condicao_preco_raw")).lower() == "no pix"
    )


def is_degraded_pix_page(
    snap: dict[str, Any], min_pix_organic: int = MIN_PIX_ORGANIC_PER_PAGE
) -> bool:
    """Indica se a pagina sofreu fallback sem precos 'no Pix' nos cards organicos."""
    return count_pix_organic_cards(snap) < min_pix_organic


def resolve_target_pages(
    requested_pages: int | None, detected_total: int | None
) -> tuple[int | None, str, bool]:
    """Resolve o total planejado de paginas, o modo de paginacao e se houve teto."""
    if requested_pages is not None and requested_pages < 1:
        raise ValueError("--pages deve ser >= 1.")

    normalized_detected: int | None = None
    if (
        isinstance(detected_total, int)
        and not isinstance(detected_total, bool)
        and detected_total >= 1
    ):
        normalized_detected = detected_total

    if requested_pages is None:
        if normalized_detected is not None:
            return normalized_detected, "dynamic", False
        return None, "dynamic_fallback", False

    if normalized_detected is not None and requested_pages > normalized_detected:
        return normalized_detected, "explicit_capped", True

    return requested_pages, "explicit", False


def format_pagination_summary(
    requested_pages: int | None,
    detected_total: int | None,
    planned_pages: int | None,
    pagination_mode: str,
    was_capped: bool,
) -> str:
    """Formata mensagem direta sobre o total de paginas detectadas e quantas serao navegadas."""
    if detected_total is not None and planned_pages is not None:
        base = (
            f"Paginacao /ofertas: {detected_total} paginas disponiveis | "
            f"Navegando {planned_pages:02d}/{detected_total:02d} paginas"
        )
        if was_capped and requested_pages is not None:
            return f"{base} (solicitado: {requested_pages}, limitado ao total disponivel)."
        return f"{base}."
    if planned_pages is not None:
        return (
            f"Paginacao /ofertas: total nao detectado | "
            f"Navegando {planned_pages:02d}/? paginas."
        )
    return (
        f"Paginacao /ofertas: total nao detectado | "
        f"Navegando modo {pagination_mode} via next_url (teto {MAX_DYNAMIC_FALLBACK_PAGES} paginas)."
    )


def collect_ofertas_live(
    pages: int | None = None,
    delay: float = DEFAULT_PAGE_DELAY_SECONDS,
    save_raw: bool = True,
    raw_dir: Path | None = None,
    on_page_collected: Callable[[int, int, dict[str, Any]], None] | None = None,
    on_pagination_detected: Callable[
        [int | None, int | None, int | None, str, bool], None
    ]
    | None = None,
    telemetry: dict[str, Any] | None = None,
    max_degraded_retries: int = DEFAULT_DEGRADED_RETRIES,
    mcp_client: ChromeDevToolsMcpClient | None = None,
    close_tab_on_exit: bool = True,
) -> tuple[list[tuple[str, dict[str, Any]]], str]:
    """Abre uma aba dedicada no Chrome local (--autoConnect) e coleta paginas de /ofertas."""
    if pages is not None and pages < 1:
        raise ValueError("--pages deve ser >= 1.")

    extract_fn = load_extract_script(REPO_ROOT)
    snapshots: list[tuple[str, dict[str, Any]]] = []
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
    target_raw_dir = raw_dir or (REPO_ROOT / "data" / "raw")
    target_home_url = "https://www.mercadolivre.com.br/ofertas#nav-header"

    t_start = time.perf_counter()
    t_connect_s = 0.0
    t_new_page_s = 0.0
    t_eval_s = 0.0
    page_timestamps: list[float] = []
    target_pages: int | None = pages
    pagination_mode = "explicit" if pages is not None else "dynamic"

    if telemetry is not None:
        telemetry.update(
            {
                "target_url": target_home_url,
                "tools": [],
                "page_id": None,
                "tab_closed": False,
                "blocked": False,
                "pages_requested": pages,
                "pagination_mode": pagination_mode,
                "total_pages_detected": None,
                "pagination_source": None,
                "pages_planned": target_pages,
                "pages_collected": 0,
                "pages_capped_to_detected": False,
                "stopped_early_no_next_url": False,
                "page_intervals_s": [],
                "degraded_retries_by_page": {},
                "timings": {},
            }
        )

    t0_connect = time.perf_counter()
    client_cm: contextlib.AbstractContextManager[ChromeDevToolsMcpClient] = (
        contextlib.nullcontext(mcp_client)
        if mcp_client is not None
        else ChromeDevToolsMcpClient(auto_connect=True)
    )
    with client_cm as client:
        t_connect_s = round(time.perf_counter() - t0_connect, 3)
        if telemetry is not None:
            telemetry["tools"] = client.list_tools()

        t0_page = time.perf_counter()
        page_id = client.new_page(target_home_url)
        t_new_page_s = round(time.perf_counter() - t0_page, 3)
        if telemetry is not None:
            telemetry["page_id"] = page_id

        keep_tab_open = False
        collection_succeeded = False
        try:
            p = 1
            while True:
                target_url = (
                    target_home_url
                    if p == 1
                    else f"https://www.mercadolivre.com.br/ofertas?page={p}"
                )
                if p >= 2:
                    if delay > 0:
                        time.sleep(delay)
                    nav_text = client.navigate_page(page_id, target_url)
                    if any(m in nav_text.lower() for m in BLOCKED_URL_MARKERS):
                        keep_tab_open = True
                        if telemetry is not None:
                            telemetry["blocked"] = True
                        raise AntiBotChallengeError(p, nav_text.splitlines()[-1][:300])

                t0_eval = time.perf_counter()
                snap = client.evaluate_script(page_id, extract_fn, wait_for_stable_dom=True)
                if p == 1:
                    t_eval_s = round(time.perf_counter() - t0_eval, 3)

                meta = snap.setdefault("meta", {})
                meta["navigation_delay_seconds"] = delay
                url_now = str(meta.get("url") or "")
                if any(m in url_now.lower() for m in BLOCKED_URL_MARKERS):
                    keep_tab_open = True
                    if telemetry is not None:
                        telemetry["blocked"] = True
                    raise AntiBotChallengeError(p, url_now)

                retries_used = 0
                pix_org = count_pix_organic_cards(snap)
                while (
                    max_degraded_retries > 0
                    and is_degraded_pix_page(snap)
                    and retries_used < max_degraded_retries
                ):
                    retries_used += 1
                    if delay > 0:
                        time.sleep(delay)
                    nav_text = client.navigate_page(page_id, target_url)
                    if any(m in nav_text.lower() for m in BLOCKED_URL_MARKERS):
                        keep_tab_open = True
                        if telemetry is not None:
                            telemetry["blocked"] = True
                        raise AntiBotChallengeError(p, nav_text.splitlines()[-1][:300])

                    snap = client.evaluate_script(
                        page_id, extract_fn, wait_for_stable_dom=True
                    )
                    meta = snap.setdefault("meta", {})
                    meta["navigation_delay_seconds"] = delay
                    url_now = str(meta.get("url") or "")
                    if any(m in url_now.lower() for m in BLOCKED_URL_MARKERS):
                        keep_tab_open = True
                        if telemetry is not None:
                            telemetry["blocked"] = True
                        raise AntiBotChallengeError(p, url_now)
                    pix_org = count_pix_organic_cards(snap)

                if p == 1:
                    raw_detected = meta.get("total_pages_detected")
                    detected_total = (
                        raw_detected
                        if isinstance(raw_detected, int)
                        and not isinstance(raw_detected, bool)
                        and raw_detected >= 1
                        else None
                    )
                    pagination_source = meta.get("pagination_source")
                    target_pages, pagination_mode, was_capped = resolve_target_pages(
                        pages, detected_total
                    )
                    if on_pagination_detected is not None:
                        on_pagination_detected(
                            pages,
                            detected_total,
                            target_pages,
                            pagination_mode,
                            was_capped,
                        )
                    elif was_capped:
                        print(
                            f"  [AVISO] {format_pagination_summary(pages, detected_total, target_pages, pagination_mode, was_capped)}"
                        )
                    if telemetry is not None:
                        telemetry["total_pages_detected"] = detected_total
                        telemetry["pagination_source"] = pagination_source
                        telemetry["pagination_mode"] = pagination_mode
                        telemetry["pages_planned"] = target_pages
                        telemetry["pages_capped_to_detected"] = was_capped

                meta["pagination_mode"] = pagination_mode
                meta["pages_planned"] = target_pages
                meta["pix_organic_cards"] = pix_org
                meta["degraded_retries_used"] = retries_used
                meta["degraded_recovered"] = bool(
                    retries_used > 0 and not is_degraded_pix_page(snap)
                )
                if telemetry is not None and retries_used > 0:
                    telemetry["degraded_retries_by_page"][p] = {
                        "retries": retries_used,
                        "pix_organic_cards": pix_org,
                        "recovered": meta["degraded_recovered"],
                    }

                page_timestamps.append(time.perf_counter())

                label = f"live_ofertas_p{p:02d}"
                if save_raw:
                    out_file = save_raw_snapshot(snap, target_raw_dir, stamp, p)
                    label = out_file.name

                display_total = target_pages if target_pages is not None else p
                if on_page_collected is not None:
                    on_page_collected(p, display_total, snap)

                snapshots.append((label, snap))

                if target_pages is not None and p >= target_pages:
                    break
                if target_pages is None and p >= MAX_DYNAMIC_FALLBACK_PAGES:
                    break
                if not meta.get("next_url"):
                    if telemetry is not None:
                        telemetry["stopped_early_no_next_url"] = True
                    break
                p += 1
            collection_succeeded = True
        finally:
            should_keep_open = keep_tab_open or (
                not close_tab_on_exit and collection_succeeded
            )
            if not should_keep_open:
                try:
                    client.close_page(page_id)
                    if telemetry is not None:
                        telemetry["tab_closed"] = True
                except Exception:
                    pass

    if telemetry is not None:
        telemetry["pages_collected"] = len(snapshots)
        telemetry["page_intervals_s"] = [
            round(page_timestamps[i] - page_timestamps[i - 1], 3)
            for i in range(1, len(page_timestamps))
        ]
        telemetry["timings"] = {
            "t_connect_s": t_connect_s,
            "t_new_page_s": t_new_page_s,
            "t_eval_s": t_eval_s,
            "t_total_s": round(time.perf_counter() - t_start, 3),
        }

    collected_count = len(snapshots)
    mode_label = (
        f"AO VIVO em /ofertas ({collected_count} paginas, modo={pagination_mode}, "
        f"delay={delay:.1f}s, salvo em data/raw/ofertas_ml_{stamp}_p*.json)"
        if save_raw
        else f"AO VIVO em /ofertas ({collected_count} paginas, modo={pagination_mode}, "
        f"delay={delay:.1f}s, execucao em memoria)"
    )
    return snapshots, mode_label


def _default_progress(page_num: int, total_pages: int, snap: dict[str, Any]) -> None:
    meta = snap.get("meta", {})
    org = meta.get("organic_cards", "-")
    pat = meta.get("sponsored_cards", "-")
    pix_org = meta.get("pix_organic_cards", "-")
    grid = meta.get("grid_items_count", "-")
    auth = meta.get("authenticated", "-")
    total = meta.get("total_cards", len(snap.get("cards", [])))
    retries = int(meta.get("degraded_retries_used", 0) or 0)
    recovered = meta.get("degraded_recovered")
    if retries > 0:
        status_tag = f"RECOVERED (retries={retries})" if recovered else f"DEGRADADO (retries={retries})"
    elif isinstance(pix_org, int) and pix_org < MIN_PIX_ORGANIC_PER_PAGE:
        status_tag = "DEGRADADO"
    else:
        status_tag = "OK"
    print(
        f"  [Pag {page_num:02d}/{total_pages:02d}] {total:>2} cards ({org} org + {pat} pat, pix_org={pix_org}) | "
        f"grid={grid} | auth={auth} | {status_tag}"
    )


def _default_pagination_summary(
    requested_pages: int | None,
    detected_total: int | None,
    planned_pages: int | None,
    pagination_mode: str,
    was_capped: bool,
) -> None:
    print(
        f"  {format_pagination_summary(requested_pages, detected_total, planned_pages, pagination_mode, was_capped)}\n"
    )


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="Coleta ofertas de mercadolivre.com.br/ofertas via Chrome MCP (--autoConnect)."
    )
    parser.add_argument(
        "--pages",
        type=int,
        default=None,
        help="Numero arbitrario de paginas de /ofertas a coletar (padrao: dinamico, todas as paginas disponiveis).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_PAGE_DELAY_SECONDS,
        help=f"Pausa em segundos entre paginas (padrao: {DEFAULT_PAGE_DELAY_SECONDS:.1f}).",
    )
    parser.add_argument(
        "--no-save-raw",
        action="store_true",
        help="Nao salva snapshots JSON em data/raw/.",
    )
    parser.add_argument(
        "--process",
        action="store_true",
        help="Valida/corrige os anuncios na pagina do produto (PDP) e gera o CSV final em data/processed/.",
    )
    parser.add_argument(
        "--no-validate-pdp",
        action="store_true",
        help="Com --process, gera o CSV direto de data/raw/ sem visitar as paginas de produto.",
    )
    parser.add_argument(
        "--pdp-limit",
        type=int,
        default=None,
        help="Com --process, limita a validacao PDP aos primeiros N anuncios unicos (padrao: todos).",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=DEFAULT_DEGRADED_RETRIES,
        help=(
            f"Maximo de recargas automaticas para paginas degradadas sem preco Pix "
            f"(padrao: {DEFAULT_DEGRADED_RETRIES}; 0 desativa)."
        ),
    )
    args = parser.parse_args()

    if args.pages is not None and args.pages < 1:
        parser.error("--pages deve ser >= 1.")

    if args.pdp_limit is not None and args.pdp_limit < 1:
        parser.error("--pdp-limit deve ser >= 1.")

    if args.max_retries < 0:
        parser.error("--max-retries deve ser >= 0.")

    save_raw = not args.no_save_raw
    if args.process and not save_raw:
        parser.error("--process exige salvar os snapshots (nao use com --no-save-raw).")

    pages_label = str(args.pages) if args.pages is not None else "dinamico"
    print(
        f"Conectando ao Chrome local via --autoConnect "
        f"(pages={pages_label}, delay={args.delay:.1f}s, max_retries={args.max_retries})..."
    )
    use_shared_pdp_session = bool(args.process and not args.no_validate_pdp)

    if use_shared_pdp_session:
        try:
            with ChromeDevToolsMcpClient(auto_connect=True) as shared_client:
                telemetry: dict[str, Any] = {}
                handoff_completed = False
                try:
                    snapshots, mode_label = collect_ofertas_live(
                        pages=args.pages,
                        delay=args.delay,
                        save_raw=save_raw,
                        on_page_collected=_default_progress,
                        on_pagination_detected=_default_pagination_summary,
                        telemetry=telemetry,
                        max_degraded_retries=args.max_retries,
                        mcp_client=shared_client,
                        close_tab_on_exit=False,
                    )
                    print(f"\nColeta concluida: {mode_label}")
                    raw_files = [
                        REPO_ROOT / "data" / "raw" / label for label, _ in snapshots
                    ]
                    stamp = raw_files[0].name.replace("ofertas_ml_", "")[:15]
                    out_csv = (
                        REPO_ROOT / "data" / "processed" / f"ofertas_ml_{stamp}.csv"
                    )
                    raw_page_id = telemetry.get("page_id")
                    shared_page_id = (
                        raw_page_id
                        if isinstance(raw_page_id, int)
                        and not isinstance(raw_page_id, bool)
                        else None
                    )
                    handoff_completed = True
                    return validate_and_process_snapshots(
                        input_paths=raw_files,
                        output_path=out_csv,
                        delay=args.delay,
                        limit=args.pdp_limit,
                        mcp_client=shared_client,
                        page_id=shared_page_id,
                    )
                finally:
                    if (
                        not handoff_completed
                        and not telemetry.get("blocked")
                        and not telemetry.get("tab_closed")
                    ):
                        orphan_page_id = telemetry.get("page_id")
                        if isinstance(orphan_page_id, int) and not isinstance(
                            orphan_page_id, bool
                        ):
                            try:
                                shared_client.close_page(orphan_page_id)
                            except Exception:
                                pass
        except AntiBotChallengeError as exc:
            print(f"\n[BLOQUEADO] {exc}")
            if exc.is_logged_in:
                print(
                    "Sessao autenticada (/logged), mas o Mercado Livre solicitou verificacao humana."
                )
            print("A aba foi mantida aberta no Chrome para verificacao manual.")
            return 1
        except Exception as exc:
            print(f"\n[ERRO] {exc}")
            return 1

    try:
        snapshots, mode_label = collect_ofertas_live(
            pages=args.pages,
            delay=args.delay,
            save_raw=save_raw,
            on_page_collected=_default_progress,
            on_pagination_detected=_default_pagination_summary,
            max_degraded_retries=args.max_retries,
        )
    except AntiBotChallengeError as exc:
        print(f"\n[BLOQUEADO] {exc}")
        if exc.is_logged_in:
            print("Sessao autenticada (/logged), mas o Mercado Livre solicitou verificacao humana.")
        print("A aba foi mantida aberta no Chrome para verificacao manual.")
        return 1
    except Exception as exc:
        print(f"\n[ERRO] {exc}")
        return 1

    print(f"\nColeta concluida: {mode_label}")
    if args.process:
        raw_files = [REPO_ROOT / "data" / "raw" / label for label, _ in snapshots]
        stamp = raw_files[0].name.replace("ofertas_ml_", "")[:15]
        out_csv = REPO_ROOT / "data" / "processed" / f"ofertas_ml_{stamp}.csv"
        return process_snapshots(
            raw_files, out_csv, sample_per_page=0, random_sample=5
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
