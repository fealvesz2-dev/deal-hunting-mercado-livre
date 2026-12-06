#!/usr/bin/env python3
"""Coletor principal de ofertas do Mercado Livre (/ofertas) via Chrome MCP (--autoConnect)."""

from __future__ import annotations

import argparse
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

DEFAULT_PAGE_DELAY_SECONDS = 2.0
DEFAULT_DEGRADED_RETRIES = 2
MIN_PIX_ORGANIC_PER_PAGE = 5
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


def collect_ofertas_live(
    pages: int = 10,
    delay: float = DEFAULT_PAGE_DELAY_SECONDS,
    save_raw: bool = True,
    raw_dir: Path | None = None,
    on_page_collected: Callable[[int, int, dict[str, Any]], None] | None = None,
    telemetry: dict[str, Any] | None = None,
    max_degraded_retries: int = DEFAULT_DEGRADED_RETRIES,
) -> tuple[list[tuple[str, dict[str, Any]]], str]:
    """Abre uma aba dedicada no Chrome local (--autoConnect) e coleta paginas de /ofertas."""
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

    if telemetry is not None:
        telemetry.update(
            {
                "target_url": target_home_url,
                "tools": [],
                "page_id": None,
                "tab_closed": False,
                "blocked": False,
                "page_intervals_s": [],
                "degraded_retries_by_page": {},
                "timings": {},
            }
        )

    t0_connect = time.perf_counter()
    with ChromeDevToolsMcpClient(auto_connect=True) as client:
        t_connect_s = round(time.perf_counter() - t0_connect, 3)
        if telemetry is not None:
            telemetry["tools"] = client.list_tools()

        t0_page = time.perf_counter()
        page_id = client.new_page(target_home_url)
        t_new_page_s = round(time.perf_counter() - t0_page, 3)
        if telemetry is not None:
            telemetry["page_id"] = page_id

        keep_tab_open = False
        try:
            for p in range(1, pages + 1):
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

                if on_page_collected is not None:
                    on_page_collected(p, pages, snap)

                snapshots.append((label, snap))
        finally:
            if not keep_tab_open:
                try:
                    client.close_page(page_id)
                    if telemetry is not None:
                        telemetry["tab_closed"] = True
                except Exception:
                    pass

    if telemetry is not None:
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

    mode_label = (
        f"AO VIVO em /ofertas ({pages} paginas, delay={delay:.1f}s, salvo em data/raw/ofertas_ml_{stamp}_p*.json)"
        if save_raw
        else f"AO VIVO em /ofertas ({pages} paginas, delay={delay:.1f}s, execucao em memoria)"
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


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="Coleta ofertas de mercadolivre.com.br/ofertas via Chrome MCP (--autoConnect)."
    )
    parser.add_argument(
        "--pages",
        type=int,
        default=10,
        help="Numero de paginas de /ofertas a coletar (padrao: 10).",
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
        help="Processa os snapshots salvos gerando CSV em data/processed/.",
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

    if args.max_retries < 0:
        parser.error("--max-retries deve ser >= 0.")

    save_raw = not args.no_save_raw
    if args.process and not save_raw:
        parser.error("--process exige salvar os snapshots (nao use com --no-save-raw).")

    print(
        f"Conectando ao Chrome local via --autoConnect "
        f"(pages={args.pages}, delay={args.delay:.1f}s, max_retries={args.max_retries})..."
    )
    try:
        snapshots, mode_label = collect_ofertas_live(
            pages=args.pages,
            delay=args.delay,
            save_raw=save_raw,
            on_page_collected=_default_progress,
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
        return process_snapshots(raw_files, out_csv, sample_per_page=0, random_sample=5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
