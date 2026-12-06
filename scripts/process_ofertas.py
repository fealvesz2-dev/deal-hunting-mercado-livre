#!/usr/bin/env python3
"""Processa snapshots JSON brutos de ofertas do Mercado Livre para CSV v0.1.0."""

from __future__ import annotations

import argparse
import csv
import glob
import json
import random
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

COLUMNS = [
    "data_extracao",
    "pagina",
    "posicao",
    "id_anuncio",
    "produto",
    "vendedor",
    "selo_oferta",
    "valor_de",
    "valor_para",
    "desconto",
    "condicao_preco",
    "parcelamento",
    "cupom",
    "frete",
    "avaliacao",
    "quantidade_vendida",
    "quantidade_vendida_min",
    "patrocinado",
    "link_anuncio",
]

TRACKING_PARAMS = {
    "pdp_filters",
    "tracking_id",
    "deal_print_id",
    "position",
    "sid",
    "wid",
    "polycard_client",
    "matt_tool",
    "matt_word",
    "matt_source",
    "matt_campaign_id",
    "matt_ad_group_id",
    "matt_match_type",
    "matt_network",
    "matt_device",
    "matt_creative",
    "matt_keyword",
    "matt_ad_position",
    "matt_ad_type",
    "matt_merchant_id",
    "matt_product_id",
    "matt_product_partition_id",
    "matt_target_id",
    "c_id",
    "c_uid",
}


def normalize_text(value: Any) -> str:
    """Normaliza espacos e remove quebras de linha."""
    if value is None:
        return ""
    text = str(value).replace("\u00a0", " ")
    text = re.sub(r"[\r\n]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def load_raw_snapshot(path: Path) -> dict[str, Any]:
    """Carrega JSON puro ou extraido de bloco ```json ... ``` salvo pelo MCP."""
    raw = path.read_text(encoding="utf-8-sig").strip()
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass

    match = re.search(r"```json\s*(\{.*?\})\s*```", raw, flags=re.DOTALL)
    if match:
        data = json.loads(match.group(1))
        if isinstance(data, dict):
            return data

    # Fallback: primeiro '{' ate o ultimo '}'
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end != -1 and end > start:
        data = json.loads(raw[start : end + 1])
        if isinstance(data, dict):
            return data

    raise ValueError(f"Nao foi possivel interpretar JSON em {path}")


def unwrap_click_url(href: str) -> str:
    """Se for link de redirecionamento patrocinado (click1), extrai o parametro url=."""
    if not href:
        return ""
    parsed = urlparse(href)
    if parsed.netloc.lower().startswith("click1."):
        for k, v in parse_qsl(parsed.query, keep_blank_values=True):
            if k.lower() == "url" and v:
                return v
    return href


def extract_id_anuncio(href: str) -> str:
    """Extrai o identificador MLB/MLBU de /p/MLB..., /up/MLBU..., wid=MLB... ou /MLB-..."""
    target = unwrap_click_url(href)
    patterns = [
        r"/p/(MLB\d+)",
        r"/up/(MLBU?\d+)",
        r"[?&#]wid=(MLB\d+)",
        r"/(MLB-?\d+)",
    ]
    for candidate in (target, href):
        if not candidate:
            continue
        for pattern in patterns:
            match = re.search(pattern, candidate, flags=re.IGNORECASE)
            if match:
                return match.group(1).replace("-", "").upper()
    return ""


def clean_link_anuncio(href: str) -> str:
    """Remove fragmento e parametros de rastreamento da URL do anuncio."""
    target = unwrap_click_url(href)
    if not target:
        return ""
    parsed = urlparse(target)
    kept_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS
    ]
    return urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.params,
            urlencode(kept_query),
            "",
        )
    )


def parse_money(raw: Any) -> float | None:
    """Converte string monetaria brasileira ('R$ 5.683,90') para float."""
    text = normalize_text(raw)
    if not text:
        return None
    match = re.search(r"(\d[\d.]*(?:,\d{1,2})?)", text)
    if not match:
        return None
    num_str = match.group(1).replace(".", "").replace(",", ".")
    return float(num_str)


def format_decimal(value: float | None, decimals: int = 2) -> str:
    """Formata float com ponto decimal ou retorna string vazia se nulo."""
    if value is None:
        return ""
    return f"{value:.{decimals}f}"


def parse_desconto(raw: Any) -> int | None:
    """Extrai percentual inteiro de desconto (ex.: '52% OFF' -> 52)."""
    text = normalize_text(raw)
    if not text:
        return None
    match = re.search(r"(\d+)\s*%", text)
    return int(match.group(1)) if match else None


def parse_review(raw: Any) -> tuple[float | None, str]:
    """Separa avaliacao (0.0-5.0) e texto fiel de quantidade_vendida."""
    text = normalize_text(raw)
    if not text:
        return None, ""

    # Remove prefixos de acessibilidade comuns caso aparecam no texto concatenado
    avaliacao: float | None = None
    rating_match = re.search(r"(?:^|\b)(\d(?:[.,]\d)?)(?=\s*(?:\||Avalia|\+|$))", text)
    if rating_match:
        candidate = float(rating_match.group(1).replace(",", "."))
        if 0.0 <= candidate <= 5.0:
            avaliacao = candidate

    sold_match = re.search(
        r"(\+?\s*\d+(?:[.,]\d+)?\s*(?:mil)?\s*vendid[oa]s?)",
        text,
        flags=re.IGNORECASE,
    )
    quantidade_vendida = normalize_text(sold_match.group(1)) if sold_match else ""
    return avaliacao, quantidade_vendida


def parse_quantidade_vendida_min(quantidade_vendida: str) -> int | None:
    """Converte '+10mil vendidos' -> 10000, '+500 vendidos' -> 500."""
    if not quantidade_vendida:
        return None
    match = re.search(r"(\d+)\s*(mil)?", quantidade_vendida, flags=re.IGNORECASE)
    if not match:
        return None
    base = int(match.group(1))
    if match.group(2):
        return base * 1000
    return base


def clean_vendedor(raw: Any) -> str:
    """Normaliza vendedor preservando o nome exibido (remove prefixo 'Por ' se houver)."""
    text = normalize_text(raw)
    if text.lower().startswith("por "):
        return text[4:].strip()
    return text


def clean_frete(raw: Any) -> str:
    """Remove duplicacao literal comum em spans de frete (ex.: 'Frete grátisFrete grátis')."""
    text = normalize_text(raw)
    if not text:
        return ""
    half = len(text) // 2
    if len(text) % 2 == 0 and text[:half] == text[half:]:
        return text[:half]
    return text


def pick_sample_indices(total: int, count: int) -> list[int]:
    """Seleciona indices distribuidos (inicio, meio, fim) para auditoria."""
    if total <= 0 or count <= 0:
        return []
    if total <= count:
        return list(range(total))
    if count == 1:
        return [0]
    step = (total - 1) / (count - 1)
    indices = sorted({round(i * step) for i in range(count)})
    while len(indices) < count:
        for cand in range(total):
            if cand not in indices:
                indices.append(cand)
                break
        indices.sort()
    return indices[:count]


def pick_random_sample(
    by_page: dict[str, list[dict[str, str]]], count: int
) -> list[dict[str, str]]:
    """Sorteia N anuncios arbitrarios espalhados pelas paginas coletadas."""
    if count <= 0 or not by_page:
        return []
    pages = sorted(by_page.keys(), key=lambda p: int(p) if p.isdigit() else 9999)
    rng = random.Random()
    chosen: list[dict[str, str]] = []
    chosen_keys: set[tuple[str, str]] = set()

    if count <= len(pages):
        selected_pages = rng.sample(pages, count)
        selected_pages.sort(key=lambda p: int(p) if p.isdigit() else 9999)
        for p in selected_pages:
            row = rng.choice(by_page[p])
            chosen.append(row)
        return chosen

    # Garante pelo menos 1 por pagina, depois completa aleatoriamente
    for p in pages:
        row = rng.choice(by_page[p])
        chosen.append(row)
        chosen_keys.add((row["pagina"], row["posicao"]))

    remaining = [
        r
        for p in pages
        for r in by_page[p]
        if (r["pagina"], r["posicao"]) not in chosen_keys
    ]
    extra = min(count - len(chosen), len(remaining))
    if extra > 0:
        chosen.extend(rng.sample(remaining, extra))
    return chosen


def process_snapshots(
    input_paths: list[Path],
    output_path: Path,
    sample_per_page: int,
    random_sample: int = 0,
) -> int:
    rows: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    raw_by_page: dict[str, int] = {}
    unique_by_page: dict[str, int] = {}
    total_raw = 0
    duplicates = 0
    errors: list[str] = []
    warnings: list[str] = []

    for input_path in input_paths:
        snapshot = load_raw_snapshot(input_path)
        meta = snapshot.get("meta", {})
        cards = snapshot.get("cards", [])

        extracted_at = normalize_text(meta.get("extracted_at"))
        data_extracao = extracted_at[:10] if len(extracted_at) >= 10 else ""
        pagina = str(meta.get("pagina") or 1)

        for card in cards:
            total_raw += 1
            raw_by_page[pagina] = raw_by_page.get(pagina, 0) + 1
            posicao = str(card.get("posicao") or "")
            href = normalize_text(card.get("href"))
            id_anuncio = extract_id_anuncio(href)

            if id_anuncio:
                if id_anuncio in seen_ids:
                    duplicates += 1
                    continue
                seen_ids.add(id_anuncio)
            else:
                warnings.append(
                    f"Pagina {pagina} pos {posicao}: id_anuncio nao extraido de href='{href}'"
                )

            unique_by_page[pagina] = unique_by_page.get(pagina, 0) + 1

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

            # Validacoes de consistencia (docs/SCHEMA_DADOS.md)
            if not produto:
                errors.append(f"Pagina {pagina} pos {posicao}: produto vazio.")
            if valor_para_num is None or valor_para_num <= 0:
                errors.append(
                    f"Pagina {pagina} pos {posicao} ({id_anuncio}): valor_para invalido ({card.get('valor_para')})."
                )
            elif valor_de_num is not None and valor_para_num > valor_de_num:
                errors.append(
                    f"Pagina {pagina} pos {posicao} ({id_anuncio}): valor_para ({valor_para_num}) > valor_de ({valor_de_num})."
                )
            if desconto_num is not None and not (1 <= desconto_num <= 99):
                errors.append(
                    f"Pagina {pagina} pos {posicao} ({id_anuncio}): desconto fora de 1..99 ({desconto_num})."
                )
            if avaliacao_num is not None and not (0.0 <= avaliacao_num <= 5.0):
                errors.append(
                    f"Pagina {pagina} pos {posicao} ({id_anuncio}): avaliacao fora de 0.0..5.0 ({avaliacao_num})."
                )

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
                    "avaliacao": f"{avaliacao_num:.1f}" if avaliacao_num is not None else "",
                    "quantidade_vendida": quantidade_vendida,
                    "quantidade_vendida_min": str(qtd_min_num) if qtd_min_num is not None else "",
                    "patrocinado": patrocinado,
                    "link_anuncio": link_anuncio,
                }
            )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)

    print("=== RESUMO DO PROCESSAMENTO ===")
    print(f"Arquivos de entrada : {len(input_paths)}")
    print(f"Arquivo de saida    : {output_path}")
    print(f"Cards brutos lidos  : {total_raw}")
    print(f"Duplicados removidos: {duplicates}")
    print(f"Linhas salvas no CSV: {len(rows)}")
    print(f"Avisos              : {len(warnings)}")
    print(f"Erros de validacao  : {len(errors)}")

    print("\n=== RESUMO POR PAGINA ===")
    for p in sorted(raw_by_page.keys(), key=lambda x: int(x) if x.isdigit() else 9999):
        print(
            f"- Pagina {p:<2}: lidos={raw_by_page[p]:>2} | unicos={unique_by_page.get(p, 0):>2} | duplicados={raw_by_page[p] - unique_by_page.get(p, 0):>2}"
        )

    print("\n=== TAXA DE PREENCHIMENTO POR COLUNA ===")
    total_saved = len(rows)
    for col in COLUMNS:
        filled = sum(1 for r in rows if r[col] != "")
        pct = (filled / total_saved * 100.0) if total_saved else 0.0
        print(f"- {col:<23}: {filled:>3}/{total_saved} ({pct:5.1f}%)")

    if warnings:
        print("\n=== AVISOS ===")
        for w in warnings:
            print(f"- {w}")

    if errors:
        print("\n=== ERROS ===")
        for e in errors:
            print(f"- {e}")

    # Amostra por pagina para auditoria manual
    by_page: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        by_page.setdefault(row["pagina"], []).append(row)

    if sample_per_page > 0:
        print(f"\n=== AMOSTRA PARA AUDITORIA MANUAL ({sample_per_page} por pagina) ===")
        for pagina, page_rows in by_page.items():
            print(f"\n--- Pagina {pagina} (total na pagina: {len(page_rows)}) ---")
            for idx in pick_sample_indices(len(page_rows), sample_per_page):
                r = page_rows[idx]
                print(
                    json.dumps(
                        {
                            "pagina": r["pagina"],
                            "posicao": r["posicao"],
                            "id_anuncio": r["id_anuncio"],
                            "produto": r["produto"],
                            "vendedor": r["vendedor"],
                            "selo_oferta": r["selo_oferta"],
                            "valor_de": r["valor_de"],
                            "valor_para": r["valor_para"],
                            "desconto": r["desconto"],
                            "condicao_preco": r["condicao_preco"],
                            "parcelamento": r["parcelamento"],
                            "cupom": r["cupom"],
                            "frete": r["frete"],
                            "avaliacao": r["avaliacao"],
                            "quantidade_vendida": r["quantidade_vendida"],
                            "quantidade_vendida_min": r["quantidade_vendida_min"],
                            "patrocinado": r["patrocinado"],
                            "link_anuncio": r["link_anuncio"],
                        },
                        ensure_ascii=False,
                    )
                )

    if random_sample > 0:
        print(f"\n=== TESTE ARBITRARIO PARA CONFERIMENTO MANUAL ({random_sample} anuncios) ===")
        for r in pick_random_sample(by_page, random_sample):
            print(
                json.dumps(
                    {
                        "pagina": r["pagina"],
                        "posicao": r["posicao"],
                        "id_anuncio": r["id_anuncio"],
                        "produto": r["produto"],
                        "vendedor": r["vendedor"],
                        "selo_oferta": r["selo_oferta"],
                        "valor_de": r["valor_de"],
                        "valor_para": r["valor_para"],
                        "desconto": r["desconto"],
                        "condicao_preco": r["condicao_preco"],
                        "parcelamento": r["parcelamento"],
                        "cupom": r["cupom"],
                        "frete": r["frete"],
                        "avaliacao": r["avaliacao"],
                        "quantidade_vendida": r["quantidade_vendida"],
                        "quantidade_vendida_min": r["quantidade_vendida_min"],
                        "patrocinado": r["patrocinado"],
                        "link_anuncio": r["link_anuncio"],
                    },
                    ensure_ascii=False,
                )
            )

    return 1 if errors else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Processa snapshots JSON de ofertas do Mercado Livre para CSV."
    )
    parser.add_argument(
        "--inputs",
        nargs="+",
        required=True,
        help="Um ou mais arquivos JSON brutos em data/raw/",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Caminho do arquivo CSV de saida em data/processed/",
    )
    parser.add_argument(
        "--sample-per-page",
        type=int,
        default=5,
        help="Quantidade de anuncios por pagina na amostra de auditoria (padrao: 5).",
    )
    parser.add_argument(
        "--random-sample",
        type=int,
        default=0,
        help="Quantidade de anuncios sorteados aleatoriamente entre as paginas (padrao: 0).",
    )
    args = parser.parse_args()

    expanded_inputs: list[Path] = []
    for pattern in args.inputs:
        matches = sorted(glob.glob(pattern))
        if matches:
            expanded_inputs.extend(Path(m) for m in matches)
        else:
            expanded_inputs.append(Path(pattern))

    output_path = Path(args.output)
    return process_snapshots(
        expanded_inputs, output_path, args.sample_per_page, args.random_sample
    )


if __name__ == "__main__":
    sys.exit(main())
