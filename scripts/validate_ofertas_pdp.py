#!/usr/bin/env python3
"""Valida e corrige os dados dos anuncios de data/raw/ visitando cada pagina de produto (PDP) antes de gerar data/processed/."""

from __future__ import annotations

import argparse
import contextlib
import csv
import glob
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from mcp_chrome_client import ChromeDevToolsMcpClient, McpClientError  # noqa: E402
from process_ofertas import (  # noqa: E402
    COLUMNS,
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
)

DEFAULT_PDP_DELAY_SECONDS = 2.0
BLOCKED_URL_MARKERS = (
    "/captcha/",
    "web-risk-verification",
    "/gz/account-verification",
)


class PdpAntiBotError(McpClientError):
    """Indica bloqueio anti-bot/verificacao humana durante a visita a pagina do produto."""

    def __init__(self, item_index: int, id_anuncio: str, url: str) -> None:
        self.item_index = item_index
        self.id_anuncio = id_anuncio
        self.url = url
        self.is_logged_in = "/logged" in url.lower()
        super().__init__(
            f"Bloqueio anti-bot/CAPTCHA no item {item_index} ({id_anuncio}): {url}"
        )


def load_product_extract_script(repo_root: Path = REPO_ROOT) -> str:
    """Carrega o script JS de extracao da pagina do produto (PDP)."""
    return (repo_root / "scripts" / "extract_product_page.js").read_text(
        encoding="utf-8"
    )


def discover_latest_raw_batch(raw_dir: Path | None = None) -> list[Path]:
    """Localiza o lote mais recente ofertas_ml_YYYY-MM-DD_HHMM_p*.json em data/raw/."""
    target_dir = raw_dir or (REPO_ROOT / "data" / "raw")
    all_pages = sorted(target_dir.glob("ofertas_ml_*_p*.json"))
    if not all_pages:
        raise FileNotFoundError(
            f"Nenhum lote encontrado em {target_dir}/ofertas_ml_*_p*.json"
        )
    batches: dict[str, list[Path]] = {}
    for p in all_pages:
        match = re.match(r"^(ofertas_ml_\d{4}-\d{2}-\d{2}_\d{4})_p\d+\.json$", p.name)
        if match:
            batches.setdefault(match.group(1), []).append(p)
    if not batches:
        raise FileNotFoundError(
            "Nenhum arquivo no padrao ofertas_ml_YYYY-MM-DD_HHMM_pXX.json"
        )
    latest_prefix = sorted(batches.keys())[-1]
    return sorted(batches[latest_prefix])


def clean_pdp_vendedor(raw: Any) -> str:
    """Normaliza nome do vendedor na PDP removendo prefixos 'Vendido por' / 'Loja oficial'."""
    text = normalize_text(raw)
    if not text:
        return ""
    text = re.sub(r"^(?:vendido\s+por\s+)", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"^(?:loja\s+oficial\s+)", "", text, flags=re.IGNORECASE).strip()
    return clean_vendedor(text)


def _parcelamento_signature(text: str) -> tuple[int, float, bool] | None:
    """Extrai assinatura semantica (parcelas, valor_parcela, sem_juros) do parcelamento."""
    cleaned = normalize_text(text)
    if not cleaned:
        return None
    match = re.search(
        r"(\d+)\s*x\s*(?:de\s*)?R\$\s*(\d[\d.]*(?:,\d{1,2})?)",
        cleaned,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    qty = int(match.group(1))
    val = float(match.group(2).replace(".", "").replace(",", "."))
    sem_juros = "sem juros" in cleaned.lower()
    return qty, round(val, 2), sem_juros


def _coupon_signature(text: str) -> tuple[str, float] | None:
    """Extrai beneficio principal do cupom: ('BRL', valor) ou ('PCT', percentual)."""
    cleaned = normalize_text(text)
    if not cleaned:
        return None
    pct_match = re.search(r"(\d+(?:[.,]\d+)?)\s*%\s*off", cleaned, flags=re.IGNORECASE)
    if pct_match:
        return "PCT", float(pct_match.group(1).replace(",", "."))
    brl_match = re.search(
        r"R\$\s*(\d[\d.]*(?:,\d{1,2})?)\s*off", cleaned, flags=re.IGNORECASE
    )
    if brl_match:
        val = float(brl_match.group(1).replace(".", "").replace(",", "."))
        return "BRL", round(val, 2)
    return None


def _sellers_equivalent(card_seller: str, pdp_seller: str) -> bool:
    """Compara vendedor do card e da PDP ignorando caixa e formato 'MARCA por Loja'."""
    a = clean_pdp_vendedor(card_seller).lower()
    b = clean_pdp_vendedor(pdp_seller).lower()
    if not a or not b:
        return a == b
    if a == b:
        return True
    if " por " in a:
        parts = [p.strip() for p in a.split(" por ") if p.strip()]
        if b in parts:
            return True
    return False


def _select_matching_offer(
    card_condicao: str, pdp_data: dict[str, Any]
) -> dict[str, Any] | None:
    """Seleciona na buybox da PDP a oferta correspondente a condicao exibida no card."""
    offers = pdp_data.get("buybox_offers") or []
    primary = pdp_data.get("primary_offer")
    card_is_pix = "pix" in normalize_text(card_condicao).lower()

    if card_is_pix:
        for off in offers:
            if (
                isinstance(off, dict)
                and "pix" in normalize_text(off.get("condicao_preco_raw")).lower()
            ):
                return off
    if isinstance(primary, dict):
        return primary
    if offers and isinstance(offers[0], dict):
        return offers[0]
    return None


def build_base_rows_from_snapshots(
    input_paths: list[Path],
) -> tuple[list[dict[str, str]], dict[str, int]]:
    """Constroi as linhas deduplicadas de 19 colunas a partir de data/raw/."""
    rows: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    total_raw = 0
    duplicates = 0

    for input_path in input_paths:
        snapshot = load_raw_snapshot(input_path)
        meta = snapshot.get("meta", {})
        cards = snapshot.get("cards", [])

        extracted_at = normalize_text(meta.get("extracted_at"))
        data_extracao = extracted_at[:10] if len(extracted_at) >= 10 else ""
        pagina = str(meta.get("pagina") or 1)

        for card in cards:
            total_raw += 1
            posicao = str(card.get("posicao") or "")
            href = normalize_text(card.get("href"))
            id_anuncio = extract_id_anuncio(href)

            if id_anuncio:
                if id_anuncio in seen_ids:
                    duplicates += 1
                    continue
                seen_ids.add(id_anuncio)

            produto = normalize_text(card.get("produto"))
            vendedor = clean_vendedor(card.get("vendedor"))
            selo_oferta = normalize_text(card.get("selo_oferta"))
            valor_de_num = parse_money(card.get("valor_de"))
            valor_para_num = parse_money(card.get("valor_para"))
            desconto_num = parse_desconto(card.get("desconto_raw"))
            condicao_preco = normalize_text(card.get("condicao_preco_raw"))
            parcelamento = normalize_text(card.get("parcelamento_raw"))
            cupom = normalize_text(card.get("cupom_raw"))
            frete = clean_frete(card.get("frete_raw"))
            avaliacao_num, quantidade_vendida = parse_review(card.get("review_raw"))
            qtd_min_num = parse_quantidade_vendida_min(quantidade_vendida)
            patrocinado = "true" if bool(card.get("patrocinado")) else "false"
            link_anuncio = clean_link_anuncio(href)

            rows.append(
                {
                    "data_extracao": data_extracao,
                    "pagina": pagina,
                    "posicao": posicao,
                    "id_anuncio": id_anuncio,
                    "produto": produto,
                    "vendedor": vendedor,
                    "selo_oferta": selo_oferta,
                    "valor_de": format_decimal(valor_de_num, 2),
                    "valor_para": format_decimal(valor_para_num, 2),
                    "desconto": str(desconto_num) if desconto_num is not None else "",
                    "condicao_preco": condicao_preco,
                    "parcelamento": parcelamento,
                    "cupom": cupom,
                    "frete": frete,
                    "avaliacao": f"{avaliacao_num:.1f}"
                    if avaliacao_num is not None
                    else "",
                    "quantidade_vendida": quantidade_vendida,
                    "quantidade_vendida_min": str(qtd_min_num)
                    if qtd_min_num is not None
                    else "",
                    "patrocinado": patrocinado,
                    "link_anuncio": link_anuncio,
                }
            )

    stats = {
        "input_files": len(input_paths),
        "total_raw": total_raw,
        "duplicates": duplicates,
        "unique_rows": len(rows),
    }
    return rows, stats


def reconcile_row_with_pdp(
    row: dict[str, str], pdp_snapshot: dict[str, Any]
) -> tuple[dict[str, str], list[dict[str, str]], str]:
    """Compara uma linha de 19 colunas com os dados reais da PDP e aplica correcoes necessarias."""
    meta = pdp_snapshot.get("meta", {})
    pdp = pdp_snapshot.get("pdp", {})

    if meta.get("unavailable") or not isinstance(pdp, dict):
        return dict(row), [], "INDISPONIVEL"

    updated = dict(row)
    changes: list[dict[str, str]] = []

    def _apply(col: str, new_val: str) -> None:
        old_val = updated.get(col, "")
        if new_val != old_val:
            updated[col] = new_val
            changes.append({"campo": col, "antes": old_val, "depois": new_val})

    # 1. Produto (titulo completo real da PDP)
    pdp_produto = normalize_text(pdp.get("produto"))
    if pdp_produto and pdp_produto != updated["produto"]:
        _apply("produto", pdp_produto)

    # 2. Bloco de preco principal (valor_para, valor_de, desconto, condicao_preco)
    offer = _select_matching_offer(updated["condicao_preco"], pdp)
    offer_tier_changed = False
    if offer is not None:
        pdp_para_num = parse_money(offer.get("valor_para"))
        pdp_de_num = parse_money(offer.get("valor_de"))
        pdp_desc_num = parse_desconto(offer.get("desconto_raw"))
        pdp_cond = normalize_text(offer.get("condicao_preco_raw"))

        if pdp_para_num is not None and pdp_para_num > 0:
            if pdp_de_num is not None and pdp_de_num < pdp_para_num:
                pdp_de_num = None
                pdp_desc_num = None
            if pdp_desc_num is not None and not (1 <= pdp_desc_num <= 99):
                pdp_desc_num = None

            pdp_para_str = format_decimal(pdp_para_num, 2)
            pdp_de_str = format_decimal(pdp_de_num, 2)
            pdp_desc_str = str(pdp_desc_num) if pdp_desc_num is not None else ""

            old_para_num = (
                float(updated["valor_para"]) if updated["valor_para"] else 0.0
            )
            if pdp_para_str != updated["valor_para"]:
                if abs(pdp_para_num - old_para_num) >= 1.0:
                    offer_tier_changed = True
                _apply("valor_para", pdp_para_str)

            # Sincroniza valor_de se ja existia no card, se mudou o preco, ou se o valor_de antigo ficou < valor_para
            old_de_num = (
                float(updated["valor_de"]) if updated["valor_de"] else None
            )
            if (
                updated["valor_de"] != ""
                or offer_tier_changed
                or (old_de_num is not None and pdp_para_num > old_de_num)
            ):
                if pdp_de_str != updated["valor_de"]:
                    _apply("valor_de", pdp_de_str)

            if updated["desconto"] != "" or offer_tier_changed:
                if pdp_desc_str != updated["desconto"]:
                    offer_tier_changed = True
                    _apply("desconto", pdp_desc_str)

            if updated["condicao_preco"].lower() != pdp_cond.lower():
                offer_tier_changed = True
                _apply("condicao_preco", pdp_cond)

        # 3. Parcelamento (compara assinatura semantica para evitar falsos positivos cosmeticos)
        pdp_parc = normalize_text(offer.get("parcelamento_raw"))
        if updated["parcelamento"] != "":
            old_sig = _parcelamento_signature(updated["parcelamento"])
            new_sig = _parcelamento_signature(pdp_parc)
            if pdp_parc and new_sig is not None and new_sig != old_sig:
                _apply("parcelamento", pdp_parc)
            elif offer_tier_changed and not pdp_parc:
                _apply("parcelamento", "")

    # 4. Vendedor (corrige caso ja preenchido no card e divergente na PDP)
    pdp_vendedor = clean_pdp_vendedor(pdp.get("vendedor_raw"))
    if (
        updated["vendedor"] != ""
        and pdp_vendedor
        and not _sellers_equivalent(updated["vendedor"], pdp_vendedor)
    ):
        _apply("vendedor", pdp_vendedor)

    # 5. Selo de oferta (preserva etiqueta exclusiva da vitrine se a oferta se manteve; atualiza se a oferta mudou)
    raw_pills = pdp.get("header_pills") or []
    pills = [normalize_text(p) for p in raw_pills if normalize_text(p)]
    if updated["selo_oferta"] != "" and pills:
        selo_lower = updated["selo_oferta"].lower()
        has_matching_pill = any(
            selo_lower in p.lower() or p.lower() in selo_lower for p in pills
        )
        if not has_matching_pill and offer_tier_changed:
            _apply("selo_oferta", pills[0])

    # 6. Cupom (valida se cupom do card continua ativo e com o mesmo beneficio)
    pdp_cupom = normalize_text(pdp.get("cupom_raw"))
    if updated["cupom"] != "":
        old_cup_sig = _coupon_signature(updated["cupom"])
        new_cup_sig = _coupon_signature(pdp_cupom)
        if not pdp_cupom:
            _apply("cupom", "")
        elif old_cup_sig != new_cup_sig:
            _apply("cupom", pdp_cupom)

    # 7. Frete (evita falso positivo entre 'Chegara gratis terca-feira' e 'Chegara gratis terca')
    pdp_frete = clean_frete(pdp.get("frete_raw"))
    if updated["frete"] != "" and pdp_frete:
        old_free = bool(re.search(r"gr[aá]tis", updated["frete"], flags=re.IGNORECASE))
        new_free = bool(re.search(r"gr[aá]tis", pdp_frete, flags=re.IGNORECASE))
        if old_free != new_free:
            _apply("frete", pdp_frete)

    # 8. Avaliacao e Quantidade vendida
    pdp_av_raw = normalize_text(pdp.get("avaliacao_raw"))
    if updated["avaliacao"] != "" and pdp_av_raw:
        try:
            av_val = float(pdp_av_raw.replace(",", "."))
            if 0.0 <= av_val <= 5.0:
                av_str = f"{av_val:.1f}"
                if av_str != updated["avaliacao"]:
                    _apply("avaliacao", av_str)
        except ValueError:
            pass

    _, pdp_qtd_text = parse_review(pdp.get("subtitle_raw"))
    pdp_qtd_min = parse_quantidade_vendida_min(pdp_qtd_text)
    if updated["quantidade_vendida"] != "" and pdp_qtd_min is not None:
        if str(pdp_qtd_min) != updated["quantidade_vendida_min"]:
            _apply("quantidade_vendida", pdp_qtd_text)
            _apply("quantidade_vendida_min", str(pdp_qtd_min))

    status = "CORRIGIDO" if changes else "INTEGRO"
    return updated, changes, status


def write_csv_atomic(rows: list[dict[str, str]], output_path: Path) -> None:
    """Escreve o CSV de 19 colunas de forma atomica (UTF-8-SIG, delimitador ';')."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(f"{output_path.name}.tmp")
    with tmp_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
    tmp_path.replace(output_path)


def _default_item_progress(
    current_idx: int,
    total_to_check: int,
    row: dict[str, str],
    changes: list[dict[str, str]],
    status: str,
) -> None:
    width = max(2, len(str(total_to_check)))
    pag = int(row["pagina"]) if row.get("pagina", "").isdigit() else 0
    pos = int(row["posicao"]) if row.get("posicao", "").isdigit() else 0
    aid = row.get("id_anuncio") or "-"

    if status == "CORRIGIDO":
        print(
            f"  [{current_idx:0{width}d}/{total_to_check:0{width}d}] {aid:<13} "
            f"(Pag {pag:02d} Pos {pos:02d}) | CORRIGIDO ({len(changes)} campo(s))"
        )
        for ch in changes:
            print(
                f"      - {ch['campo']:<22}: {ch['antes']!r} -> {ch['depois']!r}"
            )
    elif status == "INDISPONIVEL":
        print(
            f"  [{current_idx:0{width}d}/{total_to_check:0{width}d}] {aid:<13} "
            f"(Pag {pag:02d} Pos {pos:02d}) | INDISPONIVEL NA PDP (dados originais mantidos)"
        )
    else:
        print(
            f"  [{current_idx:0{width}d}/{total_to_check:0{width}d}] {aid:<13} "
            f"(Pag {pag:02d} Pos {pos:02d}) | INTEGRO"
        )


def validate_and_process_snapshots(
    input_paths: list[Path],
    output_path: Path,
    delay: float = DEFAULT_PDP_DELAY_SECONDS,
    limit: int | None = None,
    offset: int = 0,
    on_item_validated: Callable[
        [int, int, dict[str, str], list[dict[str, str]], str], None
    ]
    | None = _default_item_progress,
    summary_out: dict[str, Any] | None = None,
    mcp_client: ChromeDevToolsMcpClient | None = None,
    page_id: int | None = None,
) -> int:
    """Gera o CSV final em data/processed/ validando e corrigindo cada anuncio na pagina do produto."""
    owned_external_page = mcp_client is not None and page_id is not None
    active_page_id: int | None = page_id
    active_client: ChromeDevToolsMcpClient | None = mcp_client
    keep_tab_open = False

    try:
        if offset < 0:
            raise ValueError("--offset deve ser >= 0.")
        if limit is not None and limit < 1:
            raise ValueError("--limit deve ser >= 1.")
        if page_id is not None and mcp_client is None:
            raise ValueError("page_id exige mcp_client ativo.")

        rows, base_stats = build_base_rows_from_snapshots(input_paths)
        total_unique = len(rows)

        if total_unique == 0:
            write_csv_atomic(rows, output_path)
            print("Nenhum anuncio encontrado nos snapshots de entrada.")
            return 0

        start_idx = min(offset, total_unique)
        end_idx = (
            min(start_idx + limit, total_unique) if limit is not None else total_unique
        )
        indices_to_visit = list(range(start_idx, end_idx))
        total_to_visit = len(indices_to_visit)

        print(
            f"\nValidacao PDP: {total_unique} anuncios unicos no lote | "
            f"Verificando {total_to_visit:02d}/{total_unique:02d} anuncios (delay={delay:.1f}s).\n"
        )

        # Grava estado inicial para permitir retomada segura caso interrompido
        write_csv_atomic(rows, output_path)

        pdp_script = load_product_extract_script(REPO_ROOT)
        intact_count = 0
        corrected_rows_count = 0
        unavailable_count = 0
        changes_by_column: dict[str, int] = {}
        corrected_records: list[dict[str, Any]] = []

        if total_to_visit > 0:
            first_url = rows[indices_to_visit[0]]["link_anuncio"]
            client_cm: contextlib.AbstractContextManager[ChromeDevToolsMcpClient] = (
                contextlib.nullcontext(mcp_client)
                if mcp_client is not None
                else ChromeDevToolsMcpClient(auto_connect=True)
            )
            with client_cm as client:
                active_client = client
                try:
                    if active_page_id is None:
                        active_page_id = client.new_page(first_url)

                    for step_num, row_idx in enumerate(indices_to_visit, start=1):
                        row = rows[row_idx]
                        target_url = row["link_anuncio"]
                        aid = row.get("id_anuncio") or f"idx_{row_idx}"

                        if step_num >= 2 or owned_external_page:
                            if delay > 0:
                                time.sleep(delay)
                            nav_text = client.navigate_page(active_page_id, target_url)
                            if any(m in nav_text.lower() for m in BLOCKED_URL_MARKERS):
                                keep_tab_open = True
                                raise PdpAntiBotError(
                                    row_idx, aid, nav_text.splitlines()[-1][:300]
                                )

                        pdp_snap = client.evaluate_script(
                            active_page_id, pdp_script, wait_for_stable_dom=True
                        )
                        url_now = str(pdp_snap.get("meta", {}).get("url") or "")
                        if any(m in url_now.lower() for m in BLOCKED_URL_MARKERS):
                            keep_tab_open = True
                            raise PdpAntiBotError(row_idx, aid, url_now)

                        updated_row, changes, status = reconcile_row_with_pdp(
                            row, pdp_snap
                        )
                        rows[row_idx] = updated_row

                        if status == "CORRIGIDO":
                            corrected_rows_count += 1
                            for ch in changes:
                                col_name = ch["campo"]
                                changes_by_column[col_name] = (
                                    changes_by_column.get(col_name, 0) + 1
                                )
                            corrected_records.append(
                                {
                                    "row_index": row_idx,
                                    "pagina": updated_row["pagina"],
                                    "posicao": updated_row["posicao"],
                                    "id_anuncio": updated_row["id_anuncio"],
                                    "link_anuncio": updated_row["link_anuncio"],
                                    "changes": changes,
                                }
                            )
                            write_csv_atomic(rows, output_path)
                        elif status == "INDISPONIVEL":
                            unavailable_count += 1
                        else:
                            intact_count += 1

                        if on_item_validated is not None:
                            on_item_validated(
                                step_num, total_to_visit, updated_row, changes, status
                            )
                except PdpAntiBotError as exc:
                    write_csv_atomic(rows, output_path)
                    print(f"\n[BLOQUEADO NA PDP] {exc}")
                    print(f"Progresso salvo em: {output_path}")
                    print(
                        "A aba foi mantida aberta no Chrome para verificacao manual. "
                        f"Para retomar, use `--offset {exc.item_index}`."
                    )
                    return 1
                finally:
                    if active_page_id is not None and not keep_tab_open:
                        try:
                            client.close_page(active_page_id)
                        except Exception:
                            pass
                        active_page_id = None
    finally:
        if (
            active_page_id is not None
            and active_client is not None
            and not keep_tab_open
        ):
            try:
                active_client.close_page(active_page_id)
            except Exception:
                pass

    write_csv_atomic(rows, output_path)

    if summary_out is not None:
        summary_out.update(
            {
                "input_files": base_stats["input_files"],
                "total_raw": base_stats["total_raw"],
                "duplicates": base_stats["duplicates"],
                "total_unique": total_unique,
                "visited": total_to_visit,
                "intact": intact_count,
                "corrected_rows": corrected_rows_count,
                "unavailable": unavailable_count,
                "changes_by_column": changes_by_column,
                "corrected_records": corrected_records,
                "output_csv": str(output_path),
            }
        )

    print("\n=== RESUMO DA VALIDACAO E CORRECAO PDP ===")
    print(f"Arquivos raw lidos     : {base_stats['input_files']}")
    print(f"CSV final salvo        : {output_path}")
    print(
        f"Cards brutos / unicos  : {base_stats['total_raw']} lidos | "
        f"{total_unique} unicos ({base_stats['duplicates']} duplicados removidos)"
    )
    print(
        f"Anuncios verificados   : {total_to_visit}/{total_unique} | "
        f"Integros={intact_count} | Corrigidos={corrected_rows_count} | Indisponiveis={unavailable_count}"
    )
    if changes_by_column:
        cols_summary = ", ".join(
            f"{k}={v}" for k, v in sorted(changes_by_column.items())
        )
        print(f"Correcoes por coluna   : {cols_summary}")
    else:
        print("Correcoes por coluna   : nenhuma divergencia encontrada.")

    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description=(
            "Lê snapshots de data/raw/, valida/corrige anúncio por anúncio na página do produto "
            "e grava o CSV final de 19 colunas em data/processed/."
        )
    )
    parser.add_argument(
        "--inputs",
        nargs="+",
        default=None,
        help="Arquivos ou glob JSON em data/raw/ (padrao: lote mais recente).",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Caminho do CSV de saida (padrao: data/processed/ofertas_ml_YYYY-MM-DD_HHMM.csv do lote).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_PDP_DELAY_SECONDS,
        help=f"Pausa em segundos entre paginas de produto (padrao: {DEFAULT_PDP_DELAY_SECONDS:.1f}).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Quantidade maxima de anuncios unicos a inspecionar (padrao: todos).",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="Indice inicial (0-based) para inspecao/retomada (padrao: 0).",
    )
    args = parser.parse_args()

    if args.offset < 0:
        parser.error("--offset deve ser >= 0.")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit deve ser >= 1.")

    if args.inputs:
        expanded_inputs: list[Path] = []
        for pattern in args.inputs:
            matches = sorted(glob.glob(pattern))
            if matches:
                expanded_inputs.extend(Path(m) for m in matches)
            else:
                expanded_inputs.append(Path(pattern))
    else:
        expanded_inputs = discover_latest_raw_batch()

    if args.output:
        output_path = Path(args.output)
    else:
        prefix = re.sub(r"_p\d+\.json$", "", expanded_inputs[0].name)
        output_path = REPO_ROOT / "data" / "processed" / f"{prefix}.csv"

    try:
        return validate_and_process_snapshots(
            input_paths=expanded_inputs,
            output_path=output_path,
            delay=args.delay,
            limit=args.limit,
            offset=args.offset,
        )
    except Exception as exc:
        print(f"\n[ERRO] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
