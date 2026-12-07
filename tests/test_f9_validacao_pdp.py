#!/usr/bin/env python3
"""Teste da Feature 9: Validacao e correcao na pagina do produto (PDP) em sessao unica."""

from __future__ import annotations

import csv
import datetime
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT_LOCAL = TESTS_DIR.parent
SCRIPTS_DIR = REPO_ROOT_LOCAL / "scripts"

for path_item in (TESTS_DIR, SCRIPTS_DIR):
    if str(path_item) not in sys.path:
        sys.path.insert(0, str(path_item))

import collect_ofertas  # noqa: E402
import validate_ofertas_pdp  # noqa: E402
from cascade_context import TESTS_DATA_DIR, save_test_artifact  # noqa: E402
from mcp_chrome_client import ChromeDevToolsMcpClient  # noqa: E402
from process_ofertas import COLUMNS  # noqa: E402
from validate_ofertas_pdp import (  # noqa: E402
    DEFAULT_PDP_DELAY_SECONDS,
    load_product_extract_script,
    reconcile_row_with_pdp,
    validate_and_process_snapshots,
)

DEFAULT_LIVE_PDP_SAMPLE = 3

_MINI_DOM_HARNESS_JS = r"""
const fs = require('fs');
const fnSource = fs.readFileSync(process.argv[1], 'utf8');
const extractFn = new Function('return (' + fnSource + ')')();

class MiniEl {
  constructor(tag, attrs = {}, children = [], text = null) {
    this.tagName = String(tag || 'div').toUpperCase();
    this.attrs = { ...attrs };
    this.children = [];
    this.parentNode = null;
    this._text = text;
    for (const ch of children) {
      this.appendChild(ch);
    }
  }

  appendChild(ch) {
    ch.parentNode = this;
    this.children.push(ch);
    return ch;
  }

  cloneNode(deep = false) {
    const clonedChildren = deep ? this.children.map((c) => c.cloneNode(true)) : [];
    return new MiniEl(this.tagName, { ...this.attrs }, clonedChildren, this._text);
  }

  get textContent() {
    if (this.children.length === 0) {
      return this._text || '';
    }
    return (this._text || '') + this.children.map((c) => c.textContent).join('');
  }

  set textContent(val) {
    this.children = [];
    this._text = val == null ? '' : String(val);
  }

  _classList() {
    const cls = this.attrs.class || '';
    return cls.split(/\s+/).filter(Boolean);
  }

  matchesSimple(part) {
    let rest = part.trim();
    if (!rest) return true;

    const notMatches = [];
    rest = rest.replace(/:not\(([^)]+)\)/g, (_, inner) => {
      notMatches.push(inner.trim());
      return '';
    });

    const attrMatches = [];
    rest = rest.replace(/\[([^\]=^$*]+)(\^=|\*=|=)"?([^"\]]*)"?\]/g, (_, name, op, val) => {
      attrMatches.push({ name: name.trim(), op, val });
      return '';
    });

    const idMatches = [];
    rest = rest.replace(/#([A-Za-z0-9_-]+)/g, (_, idVal) => {
      idMatches.push(idVal);
      return '';
    });

    const classMatches = [];
    rest = rest.replace(/\.([A-Za-z0-9_-]+)/g, (_, clsVal) => {
      classMatches.push(clsVal);
      return '';
    });

    const tagName = rest.trim().toUpperCase();
    if (tagName && tagName !== '*' && this.tagName !== tagName) {
      return false;
    }
    for (const idVal of idMatches) {
      if (this.attrs.id !== idVal) return false;
    }
    const classes = this._classList();
    for (const clsVal of classMatches) {
      if (!classes.includes(clsVal)) return false;
    }
    for (const { name, op, val } of attrMatches) {
      const actual = this.attrs[name];
      if (actual == null) return false;
      const s = String(actual);
      if (op === '=' && s !== val) return false;
      if (op === '^=' && !s.startsWith(val)) return false;
      if (op === '*=' && !s.includes(val)) return false;
    }
    for (const neg of notMatches) {
      if (this.matchesSimple(neg)) return false;
    }
    return true;
  }

  matchesSelector(selector) {
    const groups = selector.split(',').map((s) => s.trim()).filter(Boolean);
    for (const group of groups) {
      const parts = group.split(/\s+/).filter(Boolean);
      if (parts.length === 0) continue;
      if (!this.matchesSimple(parts[parts.length - 1])) continue;
      let curr = this.parentNode;
      let idx = parts.length - 2;
      while (idx >= 0 && curr) {
        if (curr.matchesSimple(parts[idx])) {
          idx -= 1;
        }
        curr = curr.parentNode;
      }
      if (idx < 0) return true;
    }
    return false;
  }

  closest(selector) {
    let curr = this;
    while (curr) {
      if (curr.matchesSelector(selector)) return curr;
      curr = curr.parentNode;
    }
    return null;
  }

  querySelectorAll(selector) {
    const out = [];
    const walk = (node) => {
      for (const ch of node.children) {
        if (ch.matchesSelector(selector)) out.push(ch);
        walk(ch);
      }
    };
    walk(this);
    return out;
  }

  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
}

const el = (tag, attrs, children, text) => new MiniEl(tag, attrs, children, text);

function makeAmount(fraction, cents = null, extraClass = '') {
  const kids = [el('span', { class: 'andes-money-amount__fraction' }, [], fraction)];
  if (cents != null) {
    kids.push(el('span', { class: 'andes-money-amount__cents' }, [], cents));
  }
  const cls = ('andes-money-amount ' + extraClass).trim();
  return el('span', { class: cls }, kids);
}

async function runCase(url, title, root) {
  const scrolls = [];
  global.document = {
    title,
    querySelector: (s) => root.querySelector(s),
    querySelectorAll: (s) => root.querySelectorAll(s),
  };
  global.window = { scrollTo: (x, y) => scrolls.push([x, y]) };
  global.location = { href: url };
  global.setTimeout = (fn) => { fn(); return 0; };
  const result = await extractFn();
  return { result, scrolls };
}

(async () => {
  // 1) Fixture completa: Plano Sempre Novo filtrado + buybox Pix + exclusao de carrossel/outros vendedores
  const rootActive = el('div', { id: 'root' }, [
    el('div', { id: 'nav-header-menu' }, [
      el('div', { 'data-js': 'user-menu' }, [], 'Minha conta'),
    ]),
    el('div', { class: 'ui-pdp-header' }, [
      el('h1', { class: 'ui-pdp-title' }, [], 'Apple iPhone 17 256 GB Branco Distribuidor Autorizado'),
      el('span', { class: 'ui-pdp-subtitle' }, [], 'Novo  |  +10 mil vendidos'),
      el('span', { class: 'ui-pdp-review__rating' }, [], '4.9'),
      el('span', { class: 'ui-pdp-promotions-pill-label__trigger' }, [], 'MAIS VENDIDO'),
      el('span', { class: 'ui-pdp-promotions-pill-label' }, [], 'FULL'),
    ]),
    el('div', { id: 'price' }, [
      // Widget assinatura (deve ser descartado)
      el('div', { class: 'ui-pdp-price' }, [
        el('span', {}, [], 'Plano Sempre Novo '),
        el('div', { class: 'ui-pdp-price__second-line' }, [
          el('span', {}, [], '24x '),
          makeAmount('199', '90'),
        ]),
      ]),
      // Preco principal real
      el('div', { class: 'ui-pdp-price' }, [
        makeAmount('7.999', null, 'ui-pdp-price__original-value andes-money-amount--previous'),
        el('div', { class: 'ui-pdp-price__second-line' }, [
          makeAmount('6.314', '84'),
          el('span', { class: 'andes-money-amount__discount' }, [], '21% OFF'),
        ]),
        el('div', { id: 'pricing_price_subtitle', class: 'ui-pdp-price__subtitles' }, [
          el('span', {}, [], '12x '),
          makeAmount('526', '24'),
          el('span', {}, [], ' sem juros Vendido por Apple'),
        ]),
      ]),
    ]),
    // Oferta Pix na buybox
    el('div', { class: 'ui-pdp-buy-box-offers' }, [
      el('div', { class: 'ui-pdp-price' }, [
        makeAmount('7.999', null, 'andes-money-amount--previous'),
        el('div', { class: 'ui-pdp-price__second-line' }, [
          makeAmount('5.683', '23'),
          el('span', { class: 'andes-money-amount__discount' }, [], '28% OFF'),
        ]),
        el('span', { class: 'ui-pdp-price-breakdown__trigger-label' }, [], 'no Pix'),
      ]),
    ]),
    el('div', { id: 'seller' }, [
      el('span', { class: 'ui-pdp-seller-summary__brand-title' }, [], 'Loja Oficial Apple'),
    ]),
    el('div', { class: 'ui-vpp-coupons-awareness__checkbox-label' }, [], 'Aplicar cupom de R$ 100 OFF'),
    el('div', { id: 'buybox-form' }, [], 'Chegará grátis amanhã. Comprar agora'),
    // Carrossel e outros vendedores (devem ser excluidos)
    el('div', { class: 'ui-recommendations-carousel' }, [
      el('div', { class: 'poly-card' }, [
        el('div', { class: 'ui-pdp-price' }, [makeAmount('10', '00')]),
      ]),
    ]),
    el('div', { id: 'other-sellers-box' }, [
      el('div', { class: 'ui-pdp-other-sellers-item' }, [
        el('div', { class: 'ui-pdp-price' }, [makeAmount('999', '99')]),
      ]),
    ]),
  ]);

  // 2) Fixture anuncio pausado
  const rootPaused = el('div', { id: 'root' }, [
    el('div', { id: 'nav-header-menu' }, [
      el('div', { class: 'nav-header-user' }, [], 'Logado'),
    ]),
    el('h1', { class: 'ui-pdp-title' }, [], 'Produto Pausado'),
    el('div', { id: 'ui-pdp-main-container' }, [
      el('div', { class: 'andes-message' }, [], 'Anúncio pausado'),
    ]),
  ]);

  // 3) Fixture nao autenticado e sem preco
  const rootUnauth = el('div', { id: 'root' }, [
    el('div', { id: 'nav-header-menu' }, [
      el('a', { href: 'https://www.mercadolivre.com/login' }, [], 'Entre'),
    ]),
    el('h1', { class: 'ui-pdp-title' }, [], 'Produto Sem Preco'),
  ]);

  const activeCase = await runCase(
    'https://www.mercadolivre.com.br/iphone-17/p/MLB1055309009',
    'Apple iPhone 17 | MercadoLivre',
    rootActive
  );
  const pausedCase = await runCase(
    'https://www.mercadolivre.com.br/pausado/p/MLB0001',
    'Anuncio pausado',
    rootPaused
  );
  const unauthCase = await runCase(
    'https://www.mercadolivre.com.br/sem-preco/p/MLB0002',
    'Produto',
    rootUnauth
  );

  process.stdout.write(JSON.stringify({
    active: activeCase,
    paused: pausedCase,
    unauth: unauthCase,
  }));
})();
"""


def _run_js_dom_fixtures() -> dict[str, Any]:
    """Executa scripts/extract_product_page.js em Node.js contra fixtures DOM sinteticas."""
    node_bin = shutil.which("node")
    if not node_bin:
        raise RuntimeError("Executavel 'node' nao encontrado no PATH.")

    script_path = REPO_ROOT_LOCAL / "scripts" / "extract_product_page.js"
    # Garante carregamento valido via helper de producao
    _ = load_product_extract_script(REPO_ROOT_LOCAL)

    proc = subprocess.run(
        [node_bin, "-e", _MINI_DOM_HARNESS_JS, str(script_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return dict(json.loads(proc.stdout))


def _make_raw_snapshot_for_pdp(cards: list[dict[str, Any]], page_num: int = 1) -> dict[str, Any]:
    """Cria snapshot sintetico no formato de extract_poly_cards.js para testes de PDP."""
    return {
        "meta": {
            "url": "https://www.mercadolivre.com.br/ofertas#nav-header"
            if page_num == 1
            else f"https://www.mercadolivre.com.br/ofertas?page={page_num}",
            "title": "Ofertas | MercadoLivre Brasil",
            "pagina": page_num,
            "extracted_at": "2026-12-06T22:55:00",
            "authenticated": True,
            "grid_items_count": len(cards),
            "total_cards": len(cards),
            "organic_cards": len(cards),
            "sponsored_cards": 0,
            "total_pages_detected": 5,
            "pagination_source": "pagination_buttons",
            "next_url": f"https://www.mercadolivre.com.br/ofertas?page={page_num + 1}",
        },
        "cards": cards,
    }


def _make_base_row(**overrides: str) -> dict[str, str]:
    """Cria uma linha base valida com as 19 colunas de SCHEMA_DADOS.md."""
    base: dict[str, str] = {
        "data_extracao": "2026-12-06",
        "pagina": "1",
        "posicao": "1",
        "id_anuncio": "MLB1055309009",
        "produto": "iPhone 17 256 GB - Branco - Distribuidor Autorizado",
        "vendedor": "APPLE por Loja Oficial Apple",
        "selo_oferta": "OFERTA IMPERDÍVEL",
        "valor_de": "7999.00",
        "valor_para": "5683.00",
        "desconto": "28",
        "condicao_preco": "no Pix",
        "parcelamento": "12x R$ 526,24 sem juros",
        "cupom": "Cupom R$ 100 OFF",
        "frete": "Chegará grátis terça-feira",
        "avaliacao": "4.9",
        "quantidade_vendida": "+10mil vendidos",
        "quantidade_vendida_min": "10000",
        "patrocinado": "false",
        "link_anuncio": "https://www.mercadolivre.com.br/iphone-17/p/MLB1055309009",
    }
    base.update(overrides)
    return base


def _make_pdp_snapshot(
    *,
    produto: str = "iPhone 17 256 GB - Branco - Distribuidor Autorizado",
    vendedor_raw: str = "Loja Oficial Apple",
    header_pills: list[str] | None = None,
    primary_offer: dict[str, Any] | None = None,
    buybox_offers: list[dict[str, Any]] | None = None,
    cupom_raw: str | None = "Aplicar cupom de R$ 100 OFF",
    frete_raw: str | None = "Chegará grátis terça",
    avaliacao_raw: str | None = "4.9",
    subtitle_raw: str | None = "Novo | +10 mil vendidos",
    unavailable: bool = False,
    url: str = "https://www.mercadolivre.com.br/iphone-17/p/MLB1055309009",
) -> dict[str, Any]:
    """Cria snapshot sintetico de PDP no formato real de extract_product_page.js."""
    default_primary = {
        "source": "main_price",
        "valor_de": "R$ 7.999",
        "valor_para": "R$ 6.314,84",
        "desconto_raw": "21% OFF",
        "condicao_preco_raw": None,
        "parcelamento_raw": "12x R$ 526,24 sem juros",
    }
    default_pix = {
        "source": "buybox_offer",
        "valor_de": "R$ 7.999",
        "valor_para": "R$ 5.683,23",
        "desconto_raw": "28% OFF",
        "condicao_preco_raw": "no Pix",
        "parcelamento_raw": "12x de R$ 526,24 sem juros",
    }
    return {
        "meta": {
            "url": url,
            "title": produto,
            "extracted_at": "2026-12-06T22:56:00",
            "authenticated": True,
            "unavailable": unavailable,
            "status_messages": ["Anúncio pausado"] if unavailable else [],
        },
        "pdp": {
            "produto": produto,
            "subtitle_raw": subtitle_raw,
            "avaliacao_raw": avaliacao_raw,
            "header_pills": ["MAIS VENDIDO"] if header_pills is None else header_pills,
            "vendedor_raw": vendedor_raw,
            "cupom_raw": cupom_raw,
            "frete_raw": frete_raw,
            "primary_offer": default_primary if primary_offer is None else primary_offer,
            "buybox_offers": [default_pix] if buybox_offers is None else buybox_offers,
        },
    }


class _FakePdpMcpClient:
    """Mock deterministico de ChromeDevToolsMcpClient para pipeline PDP e sessao unica."""

    def __init__(
        self,
        eval_responses: list[dict[str, Any]],
        nav_responses: list[str] | None = None,
        page_id: int = 909,
    ) -> None:
        self._eval_responses = list(eval_responses)
        self._nav_responses = list(nav_responses or [])
        self._page_id = page_id
        self.enter_count = 0
        self.exit_count = 0
        self.new_page_calls: list[str] = []
        self.navigate_calls: list[tuple[int, str]] = []
        self.close_calls: list[int] = []

    def __enter__(self) -> _FakePdpMcpClient:
        self.enter_count += 1
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.exit_count += 1

    def list_tools(self) -> list[str]:
        return ["new_page", "navigate_page", "evaluate_script", "close_page"]

    def new_page(self, url: str) -> int:
        self.new_page_calls.append(url)
        return self._page_id

    def navigate_page(self, page_id: int, url: str) -> str:
        self.navigate_calls.append((page_id, url))
        if self._nav_responses:
            return self._nav_responses.pop(0)
        return f"Navigated to {url}"

    def evaluate_script(
        self, page_id: int, function_src: str, wait_for_stable_dom: bool = True
    ) -> dict[str, Any]:
        if len(self._eval_responses) > 1:
            return self._eval_responses.pop(0)
        return dict(self._eval_responses[0])

    def close_page(self, page_id: int) -> None:
        self.close_calls.append(page_id)


def _run_pipeline_scenarios() -> dict[str, Any]:
    """Executa cenarios deterministicos offline de validate_and_process_snapshots e collect_ofertas."""
    cards_p1 = [
        {
            "posicao": 1,
            "produto": "Produto Truncado...",
            "vendedor": "LOJA A",
            "selo_oferta": "OFERTA DO DIA",
            "valor_de": "R$ 200",
            "valor_para": "R$ 150",
            "desconto_raw": "25% OFF",
            "condicao_preco_raw": "no Pix",
            "parcelamento_raw": "10x R$ 15,00 sem juros",
            "cupom_raw": "Cupom R$ 10 OFF",
            "frete_raw": "Chegará grátis amanhã",
            "review_raw": "4.8 (+500 vendidos)",
            "patrocinado": False,
            "href": "https://www.mercadolivre.com.br/prod-a/p/MLB9001?tracking_id=abc",
        },
        {
            "posicao": 2,
            "produto": "Produto B Completo",
            "vendedor": "LOJA B",
            "selo_oferta": "MAIS VENDIDO",
            "valor_de": "R$ 300",
            "valor_para": "R$ 250",
            "desconto_raw": "17% OFF",
            "condicao_preco_raw": None,
            "parcelamento_raw": "5x R$ 50,00 sem juros",
            "cupom_raw": None,
            "frete_raw": "Chegará grátis quinta-feira",
            "review_raw": "4.5 (+100 vendidos)",
            "patrocinado": False,
            "href": "https://www.mercadolivre.com.br/prod-b/p/MLB9002",
        },
        # Duplicado proposital de MLB9001
        {
            "posicao": 3,
            "produto": "Produto Truncado...",
            "valor_para": "R$ 150",
            "patrocinado": False,
            "href": "https://www.mercadolivre.com.br/prod-a/p/MLB9001",
        },
        {
            "posicao": 4,
            "produto": "Produto C Pausado",
            "valor_para": "R$ 90",
            "patrocinado": False,
            "href": "https://www.mercadolivre.com.br/prod-c/p/MLB9003",
        },
    ]

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        raw_path = tmp_dir / "ofertas_ml_2026-12-06_2300_p01.json"
        raw_path.write_text(
            json.dumps(_make_raw_snapshot_for_pdp(cards_p1, page_num=1), ensure_ascii=False),
            encoding="utf-8",
        )
        out_csv = tmp_dir / "processed" / "ofertas_ml_2026-12-06_2300.csv"

        pdp_a = _make_pdp_snapshot(
            produto="Produto A Titulo Real Completo",
            vendedor_raw="Vendido por LOJA A",
            header_pills=["OFERTA DO DIA"],
            buybox_offers=[
                {
                    "source": "buybox_offer",
                    "valor_de": "R$ 200,00",
                    "valor_para": "R$ 150,47",
                    "desconto_raw": "25% OFF",
                    "condicao_preco_raw": "no Pix",
                    "parcelamento_raw": "10x R$ 15,00 sem juros",
                }
            ],
            cupom_raw="Aplicar cupom de R$ 10 OFF",
            frete_raw="Chegará grátis quinta",
            avaliacao_raw="4.8",
            subtitle_raw="Novo | +500 vendidos",
            url="https://www.mercadolivre.com.br/prod-a/p/MLB9001",
        )
        pdp_b = _make_pdp_snapshot(
            produto="Produto B Completo",
            vendedor_raw="LOJA B",
            header_pills=["MAIS VENDIDO"],
            primary_offer={
                "source": "main_price",
                "valor_de": "R$ 300,00",
                "valor_para": "R$ 250,00",
                "desconto_raw": "17% OFF",
                "condicao_preco_raw": None,
                "parcelamento_raw": "5x R$ 50,00 sem juros",
            },
            buybox_offers=[],
            cupom_raw=None,
            frete_raw="Chegará grátis quinta",
            avaliacao_raw="4.5",
            subtitle_raw="Novo | +100 vendidos",
            url="https://www.mercadolivre.com.br/prod-b/p/MLB9002",
        )

        client_limit = _FakePdpMcpClient(eval_responses=[pdp_a, pdp_b])
        callbacks: list[dict[str, Any]] = []
        summary: dict[str, Any] = {}
        with (
            patch.object(validate_ofertas_pdp, "ChromeDevToolsMcpClient", return_value=client_limit),
            patch.object(validate_ofertas_pdp, "load_product_extract_script", return_value="() => ({})"),
        ):
            rc_ok = validate_and_process_snapshots(
                input_paths=[raw_path],
                output_path=out_csv,
                delay=0.0,
                limit=2,
                offset=0,
                on_item_validated=lambda idx, tot, row, ch, st: callbacks.append(
                    {"idx": idx, "tot": tot, "id": row["id_anuncio"], "status": st, "changes": ch}
                ),
                summary_out=summary,
            )

        raw_bytes = out_csv.read_bytes()
        with out_csv.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter=";")
            csv_headers = list(reader.fieldnames or [])
            csv_rows = list(reader)

        # Cenario anti-bot com offset=1 e retomada mantendo aba aberta
        client_antibot = _FakePdpMcpClient(
            eval_responses=[
                pdp_b,
                _make_pdp_snapshot(url="https://www.mercadolivre.com.br/web-risk-verification/logged"),
            ]
        )
        out_csv_ab = tmp_dir / "processed" / "antibot.csv"
        with (
            patch.object(validate_ofertas_pdp, "ChromeDevToolsMcpClient", return_value=client_antibot),
            patch.object(validate_ofertas_pdp, "load_product_extract_script", return_value="() => ({})"),
        ):
            rc_ab = validate_and_process_snapshots(
                input_paths=[raw_path],
                output_path=out_csv_ab,
                delay=0.0,
                offset=1,
            )
        ab_csv_exists = out_csv_ab.exists()

    # Cenario de integracao em collect_ofertas.main() com sessao unica compartilhada
    cards_prod = [
        {
            "posicao": idx + 1,
            "produto": f"Oferta Card {idx + 1}",
            "vendedor": "LOJA OFICIAL",
            "selo_oferta": "OFERTA DO DIA",
            "valor_de": "R$ 500",
            "valor_para": "R$ 400",
            "desconto_raw": "20% OFF",
            "condicao_preco_raw": "no Pix",
            "parcelamento_raw": "10x R$ 40,00 sem juros",
            "patrocinado": False,
            "href": f"https://www.mercadolivre.com.br/item/p/MLB700{idx + 1}",
        }
        for idx in range(6)
    ]
    eval_shared = [
        _make_raw_snapshot_for_pdp(cards_prod, page_num=1),
        _make_raw_snapshot_for_pdp(
            [{**c, "href": f"https://www.mercadolivre.com.br/item/p/MLB710{i + 1}"} for i, c in enumerate(cards_prod)],
            page_num=2,
        ),
        _make_pdp_snapshot(
            produto="Oferta Card 1 Titulo Real",
            buybox_offers=[
                {
                    "source": "buybox_offer",
                    "valor_de": "R$ 500,00",
                    "valor_para": "R$ 400,89",
                    "desconto_raw": "20% OFF",
                    "condicao_preco_raw": "no Pix",
                    "parcelamento_raw": "10x R$ 40,00 sem juros",
                }
            ],
            url="https://www.mercadolivre.com.br/item/p/MLB7001",
        ),
        _make_pdp_snapshot(
            produto="Oferta Card 2",
            buybox_offers=[
                {
                    "source": "buybox_offer",
                    "valor_de": "R$ 500,00",
                    "valor_para": "R$ 400,00",
                    "desconto_raw": "20% OFF",
                    "condicao_preco_raw": "no Pix",
                    "parcelamento_raw": "10x R$ 40,00 sem juros",
                }
            ],
            url="https://www.mercadolivre.com.br/item/p/MLB7002",
        ),
    ]
    shared_spy = _FakePdpMcpClient(eval_responses=eval_shared, page_id=777)

    with tempfile.TemporaryDirectory() as tmp_prod:
        prod_root = Path(tmp_prod)
        (prod_root / "scripts").mkdir(parents=True)
        (prod_root / "scripts" / "extract_poly_cards.js").write_text("() => ({})", encoding="utf-8")
        (prod_root / "scripts" / "extract_product_page.js").write_text("() => ({})", encoding="utf-8")

        created_clients: list[_FakePdpMcpClient] = []

        def _client_factory(auto_connect: bool = True) -> _FakePdpMcpClient:
            created_clients.append(shared_spy)
            return shared_spy

        with (
            patch.object(collect_ofertas, "REPO_ROOT", prod_root),
            patch.object(validate_ofertas_pdp, "REPO_ROOT", prod_root),
            patch.object(collect_ofertas, "ChromeDevToolsMcpClient", side_effect=_client_factory),
            patch.object(
                validate_ofertas_pdp,
                "ChromeDevToolsMcpClient",
                side_effect=AssertionError("Validacao PDP integrada nao deveria abrir segunda instancia MCP!"),
            ),
            patch.object(
                sys,
                "argv",
                ["collect_ofertas.py", "--pages", "2", "--delay", "0", "--process", "--pdp-limit", "2"],
            ),
        ):
            rc_shared = collect_ofertas.main()

        shared_csvs = list((prod_root / "data" / "processed").glob("ofertas_ml_*.csv"))
        shared_csv_text = shared_csvs[0].read_text(encoding="utf-8-sig") if shared_csvs else ""

    # Fallback --no-validate-pdp em diretorio isolado nao deve chamar validacao PDP
    no_pdp_spy = _FakePdpMcpClient(
        eval_responses=[_make_raw_snapshot_for_pdp(cards_prod, page_num=1)],
        page_id=888,
    )
    with tempfile.TemporaryDirectory() as tmp_no_pdp:
        no_pdp_root = Path(tmp_no_pdp)
        (no_pdp_root / "scripts").mkdir(parents=True)
        (no_pdp_root / "scripts" / "extract_poly_cards.js").write_text("() => ({})", encoding="utf-8")
        with (
            patch.object(collect_ofertas, "REPO_ROOT", no_pdp_root),
            patch.object(collect_ofertas, "ChromeDevToolsMcpClient", return_value=no_pdp_spy),
            patch.object(
                collect_ofertas,
                "validate_and_process_snapshots",
                side_effect=AssertionError("--no-validate-pdp nao deve chamar validate_and_process_snapshots!"),
            ),
            patch.object(
                sys,
                "argv",
                ["collect_ofertas.py", "--pages", "1", "--delay", "0", "--process", "--no-validate-pdp"],
            ),
        ):
            rc_no_pdp = collect_ofertas.main()

    return {
        "pipeline_limit_offset": {
            "rc": rc_ok,
            "summary": summary,
            "callbacks": callbacks,
            "has_utf8_bom": raw_bytes.startswith(b"\xef\xbb\xbf"),
            "csv_headers": csv_headers,
            "csv_rows": csv_rows,
            "new_page_calls": client_limit.new_page_calls,
            "navigate_calls": client_limit.navigate_calls,
            "close_calls": client_limit.close_calls,
        },
        "antibot_resume": {
            "rc": rc_ab,
            "csv_exists": ab_csv_exists,
            "new_page_calls": client_antibot.new_page_calls,
            "navigate_calls": client_antibot.navigate_calls,
            "close_calls": client_antibot.close_calls,
        },
        "shared_session_production": {
            "rc": rc_shared,
            "client_creations": len(created_clients),
            "enter_count": shared_spy.enter_count,
            "exit_count": shared_spy.exit_count,
            "new_page_calls": shared_spy.new_page_calls,
            "navigate_calls": [[pid, url] for pid, url in shared_spy.navigate_calls],
            "close_calls": shared_spy.close_calls,
            "csv_count": len(shared_csvs),
            "contains_corrected_price": "400.89" in shared_csv_text,
            "contains_corrected_title": "Oferta Card 1 Titulo Real" in shared_csv_text,
            "no_validate_pdp_rc": rc_no_pdp,
            "no_validate_pdp_close_calls": no_pdp_spy.close_calls,
        },
    }


def run_f9_pdp_validation(
    live_input_paths: list[Path] | None = None,
    mcp_client: ChromeDevToolsMcpClient | None = None,
    pdp_delay: float = DEFAULT_PDP_DELAY_SECONDS,
    pdp_sample: int = DEFAULT_LIVE_PDP_SAMPLE,
    on_live_item_validated: Callable[
        [int, int, dict[str, str], list[dict[str, str]], str], None
    ]
    | None = None,
) -> dict[str, Any]:
    """Executa cenarios deterministicos da F9 e, quando em cascata ao vivo, valida amostra real de PDPs."""
    js_fixtures = _run_js_dom_fixtures()

    # Cenarios de reconciliacao real + limites de schema
    row_divergent = _make_base_row(
        produto="iPhone 17 256 GB...",
        vendedor="LOJA ANTIGA",
        selo_oferta="OFERTA DO DIA",
        valor_de="8000.00",
        valor_para="5700.00",
        desconto="29",
        condicao_preco="no Pix",
        parcelamento="10x R$ 600,00 sem juros",
        cupom="Cupom R$ 50 OFF",
        frete="Frete R$ 25",
        avaliacao="4.7",
        quantidade_vendida="+5mil vendidos",
        quantidade_vendida_min="5000",
    )
    pdp_divergent = _make_pdp_snapshot(
        produto="iPhone 17 256 GB - Branco - Distribuidor Autorizado",
        vendedor_raw="Vendido por Loja Oficial Apple",
        header_pills=["MAIS VENDIDO"],
        buybox_offers=[
            {
                "source": "buybox_offer",
                "valor_de": "R$ 7.999",
                "valor_para": "R$ 5.499,90",
                "desconto_raw": "31% OFF",
                "condicao_preco_raw": "no Pix",
                "parcelamento_raw": "12x R$ 526,24 sem juros",
            }
        ],
        cupom_raw="Aplicar cupom de R$ 100 OFF",
        frete_raw="Chegará grátis amanhã",
        avaliacao_raw="4.9",
        subtitle_raw="Novo | +10 mil vendidos",
    )
    updated_div, changes_div, status_div = reconcile_row_with_pdp(row_divergent, pdp_divergent)

    # Trava de limites do SCHEMA_DADOS.md (valor_de < valor_para e desconto fora de 1..99 ignorados)
    row_bounds = _make_base_row(
        produto="Produto Limite",
        valor_de="500.00",
        valor_para="400.00",
        desconto="20",
        avaliacao="4.5",
        condicao_preco="",
    )
    pdp_bad_bounds = _make_pdp_snapshot(
        produto="Produto Limite",
        primary_offer={
            "source": "main_price",
            "valor_de": "R$ 300,00",
            "valor_para": "R$ 400,00",
            "desconto_raw": "100% OFF",
            "condicao_preco_raw": None,
            "parcelamento_raw": "",
        },
        buybox_offers=[],
        avaliacao_raw="5.8",
        cupom_raw=None,
        frete_raw=None,
    )
    updated_bounds, changes_bounds, status_bounds = reconcile_row_with_pdp(
        row_bounds, pdp_bad_bounds
    )

    # Anti-falso-positivo: apenas centavos ocultos + equivalencias semanticas + indisponivel
    row_cents = _make_base_row()
    pdp_cents = _make_pdp_snapshot()
    updated_cents, changes_cents, status_cents = reconcile_row_with_pdp(row_cents, pdp_cents)

    row_cosmetic = _make_base_row(valor_para="5683.23")
    pdp_cosmetic = _make_pdp_snapshot()
    updated_cosmetic, changes_cosmetic, status_cosmetic = reconcile_row_with_pdp(
        row_cosmetic, pdp_cosmetic
    )

    row_unavail = _make_base_row()
    pdp_unavail = _make_pdp_snapshot(unavailable=True, produto="Anuncio Pausado")
    updated_unavail, changes_unavail, status_unavail = reconcile_row_with_pdp(
        row_unavail, pdp_unavail
    )

    pipeline_scenarios = _run_pipeline_scenarios()

    executed_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")

    live_pdp_summary: dict[str, Any] | None = None
    if live_input_paths is not None and mcp_client is not None:
        probe_csv = TESTS_DATA_DIR / "f9" / f"f9_ofertas_pdp_probe_{stamp}.csv"
        summary_out: dict[str, Any] = {}
        live_rc = validate_and_process_snapshots(
            input_paths=live_input_paths,
            output_path=probe_csv,
            delay=pdp_delay,
            limit=pdp_sample,
            on_item_validated=on_live_item_validated,
            summary_out=summary_out,
            mcp_client=mcp_client,
        )
        live_pdp_summary = {
            "exit_code": live_rc,
            "pdp_sample": pdp_sample,
            "pdp_delay": pdp_delay,
            **summary_out,
        }

    source = "cascade_live_pdp" if live_pdp_summary is not None else "offline_isolated"
    payload: dict[str, Any] = {
        "feature": "F9_validacao_e_correcao_pdp",
        "source": source,
        "executed_at": executed_at,
        "scenarios": {
            "js_dom_fixtures": js_fixtures,
            "reconcile_divergent": {
                "status": status_div,
                "changes": changes_div,
                "updated": updated_div,
            },
            "reconcile_schema_bounds": {
                "status": status_bounds,
                "changes": changes_bounds,
                "updated": updated_bounds,
            },
            "reconcile_hidden_cents_only": {
                "status": status_cents,
                "changes": changes_cents,
                "updated": updated_cents,
            },
            "reconcile_cosmetic_intact": {
                "status": status_cosmetic,
                "changes": changes_cosmetic,
                "updated": updated_cosmetic,
            },
            "reconcile_unavailable": {
                "status": status_unavail,
                "changes": changes_unavail,
                "updated": updated_unavail,
                "original": row_unavail,
            },
            **pipeline_scenarios,
        },
        "live_pdp": live_pdp_summary,
    }

    artifact_path = save_test_artifact(
        "f9", f"f9_validacao_pdp_{stamp}.json", payload
    )
    return {
        "payload": payload,
        "artifact_path": artifact_path,
    }


class TestF9ValidacaoPdp(unittest.TestCase):
    """Valida extrator JS da PDP, reconciliacao anti-falso-positivo, pipeline CSV e sessao unica."""

    LIVE_F9_RESULT: dict[str, Any] | None = None
    f9_result: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if cls.LIVE_F9_RESULT is not None:
            cls.f9_result = cls.LIVE_F9_RESULT
        else:
            cls.f9_result = run_f9_pdp_validation()

    def test_01_extrator_js_dom_pdp_isolamento_e_assinaturas(self) -> None:
        """Executa extract_product_page.js em Node.js validando Plano Sempre Novo, buybox Pix e exclusoes."""
        js = self.f9_result["payload"]["scenarios"]["js_dom_fixtures"]

        active = js["active"]
        meta_a = active["result"]["meta"]
        pdp_a = active["result"]["pdp"]
        self.assertGreaterEqual(len(active["scrolls"]), 2)
        self.assertIs(meta_a["authenticated"], True)
        self.assertIs(meta_a["unavailable"], False)
        self.assertEqual(
            pdp_a["produto"],
            "Apple iPhone 17 256 GB Branco Distribuidor Autorizado",
        )
        self.assertEqual(pdp_a["subtitle_raw"], "Novo | +10 mil vendidos")
        self.assertEqual(pdp_a["avaliacao_raw"], "4.9")
        self.assertEqual(pdp_a["header_pills"], ["MAIS VENDIDO"])
        self.assertEqual(pdp_a["vendedor_raw"], "Loja Oficial Apple")
        self.assertEqual(pdp_a["cupom_raw"], "Aplicar cupom de R$ 100 OFF")
        self.assertEqual(pdp_a["frete_raw"], "Chegará grátis amanhã")

        primary = pdp_a["primary_offer"]
        self.assertEqual(primary["valor_de"], "R$ 7.999")
        self.assertEqual(primary["valor_para"], "R$ 6.314,84")
        self.assertEqual(primary["desconto_raw"], "21% OFF")
        self.assertEqual(primary["parcelamento_raw"], "12x R$ 526,24 sem juros")

        # Plano Sempre Novo (199,90) e precos de carrossel (10,00) / outros vendedores (999,99) nao entram
        offers = pdp_a["buybox_offers"]
        self.assertEqual(len(offers), 2)
        self.assertEqual(offers[1]["condicao_preco_raw"], "no Pix")
        self.assertEqual(offers[1]["valor_para"], "R$ 5.683,23")
        self.assertEqual(offers[1]["desconto_raw"], "28% OFF")

        paused = js["paused"]["result"]
        self.assertIs(paused["meta"]["unavailable"], True)
        self.assertIn("Anúncio pausado", paused["meta"]["status_messages"])

        unauth = js["unauth"]["result"]
        self.assertIs(unauth["meta"]["authenticated"], False)
        self.assertIs(unauth["meta"]["unavailable"], True)

    def test_02_reconciliacao_divergencias_reais_e_limites_schema(self) -> None:
        """Valida correcoes reais na PDP (incluindo buybox Pix e selo) e travas de SCHEMA_DADOS.md."""
        div = self.f9_result["payload"]["scenarios"]["reconcile_divergent"]
        self.assertEqual(div["status"], "CORRIGIDO")
        changed_cols = {ch["campo"] for ch in div["changes"]}
        self.assertTrue(
            {
                "produto",
                "vendedor",
                "selo_oferta",
                "valor_de",
                "valor_para",
                "desconto",
                "parcelamento",
                "cupom",
                "frete",
                "avaliacao",
                "quantidade_vendida",
                "quantidade_vendida_min",
            }.issubset(changed_cols)
        )
        self.assertEqual(div["updated"]["valor_para"], "5499.90")
        self.assertEqual(div["updated"]["valor_de"], "7999.00")
        self.assertEqual(div["updated"]["desconto"], "31")
        self.assertEqual(div["updated"]["selo_oferta"], "MAIS VENDIDO")
        self.assertEqual(div["updated"]["quantidade_vendida_min"], "10000")

        bounds = self.f9_result["payload"]["scenarios"]["reconcile_schema_bounds"]
        self.assertEqual(bounds["updated"]["valor_de"], "")
        self.assertEqual(bounds["updated"]["desconto"], "")
        self.assertEqual(bounds["updated"]["avaliacao"], "4.5")

    def test_03_equivalencia_semantica_anti_falso_positivo_e_indisponivel(self) -> None:
        """Garante preservacao do selo em ajuste de centavos, anti-falso-positivo e status INDISPONIVEL."""
        cents = self.f9_result["payload"]["scenarios"]["reconcile_hidden_cents_only"]
        self.assertEqual(cents["status"], "CORRIGIDO")
        self.assertEqual([ch["campo"] for ch in cents["changes"]], ["valor_para"])
        self.assertEqual(cents["updated"]["valor_para"], "5683.23")
        self.assertEqual(cents["updated"]["selo_oferta"], "OFERTA IMPERDÍVEL")

        cosmetic = self.f9_result["payload"]["scenarios"]["reconcile_cosmetic_intact"]
        self.assertEqual(cosmetic["status"], "INTEGRO")
        self.assertEqual(cosmetic["changes"], [])

        unavail = self.f9_result["payload"]["scenarios"]["reconcile_unavailable"]
        self.assertEqual(unavail["status"], "INDISPONIVEL")
        self.assertEqual(unavail["changes"], [])
        self.assertEqual(unavail["updated"], unavail["original"])

    def test_04_pipeline_validate_snapshots_limit_offset_csv_e_antibot(self) -> None:
        """Valida deduplicacao, --limit/--offset, CSV UTF-8-SIG de 19 colunas e retomada anti-bot."""
        p = self.f9_result["payload"]["scenarios"]["pipeline_limit_offset"]
        self.assertEqual(p["rc"], 0)
        self.assertIs(p["has_utf8_bom"], True)
        self.assertEqual(p["csv_headers"], COLUMNS)
        self.assertEqual(len(p["csv_headers"]), 19)
        self.assertEqual(p["summary"]["total_raw"], 4)
        self.assertEqual(p["summary"]["duplicates"], 1)
        self.assertEqual(p["summary"]["total_unique"], 3)
        self.assertEqual(p["summary"]["visited"], 2)
        self.assertEqual(p["summary"]["corrected_rows"], 1)
        self.assertEqual(p["summary"]["intact"], 1)
        self.assertEqual(len(p["callbacks"]), 2)
        self.assertEqual(len(p["csv_rows"]), 3)
        self.assertEqual(p["csv_rows"][0]["produto"], "Produto A Titulo Real Completo")
        self.assertEqual(p["csv_rows"][0]["valor_para"], "150.47")
        self.assertEqual(
            p["csv_rows"][0]["link_anuncio"],
            "https://www.mercadolivre.com.br/prod-a/p/MLB9001",
        )
        self.assertEqual(p["close_calls"], [909])

        ab = self.f9_result["payload"]["scenarios"]["antibot_resume"]
        self.assertEqual(ab["rc"], 1)
        self.assertIs(ab["csv_exists"], True)
        self.assertEqual(ab["close_calls"], [])
        self.assertEqual(
            ab["new_page_calls"], ["https://www.mercadolivre.com.br/prod-b/p/MLB9002"]
        )

    def test_05_integracao_producao_sessao_e_aba_unica_collect_ofertas(self) -> None:
        """Confirma 1 unica sessao MCP e 1 unica aba entre coleta /ofertas e PDP em collect_ofertas.py."""
        s = self.f9_result["payload"]["scenarios"]["shared_session_production"]
        self.assertEqual(s["rc"], 0)
        self.assertEqual(s["client_creations"], 1)
        self.assertEqual(s["enter_count"], 1)
        self.assertEqual(s["exit_count"], 1)
        self.assertEqual(
            s["new_page_calls"], ["https://www.mercadolivre.com.br/ofertas#nav-header"]
        )
        self.assertEqual(
            s["navigate_calls"],
            [
                [777, "https://www.mercadolivre.com.br/ofertas?page=2"],
                [777, "https://www.mercadolivre.com.br/item/p/MLB7001"],
                [777, "https://www.mercadolivre.com.br/item/p/MLB7002"],
            ],
        )
        self.assertEqual(s["close_calls"], [777])
        self.assertEqual(s["csv_count"], 1)
        self.assertIs(s["contains_corrected_price"], True)
        self.assertIs(s["contains_corrected_title"], True)
        self.assertEqual(s["no_validate_pdp_rc"], 0)
        self.assertEqual(s["no_validate_pdp_close_calls"], [888])

    def test_06_integracao_cascata_e_artefato_f9(self) -> None:
        """Valida artefato JSON em data/tests/f9/ e, em cascata ao vivo, o CSV validado na PDP."""
        payload = self.f9_result["payload"]
        artifact_path = Path(self.f9_result["artifact_path"])
        self.assertTrue(
            artifact_path.exists(), f"Artefato F9 nao encontrado: {artifact_path}"
        )
        saved = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertEqual(saved.get("feature"), "F9_validacao_e_correcao_pdp")

        if payload.get("source") == "cascade_live_pdp":
            live = payload.get("live_pdp") or {}
            self.assertEqual(live.get("exit_code"), 0, f"Validacao PDP ao vivo falhou: {live}")
            visited = int(live.get("visited", 0))
            sample_max = int(live.get("pdp_sample", DEFAULT_LIVE_PDP_SAMPLE))
            self.assertGreaterEqual(visited, 1)
            self.assertLessEqual(visited, sample_max)
            self.assertEqual(
                int(live.get("intact", 0))
                + int(live.get("corrected_rows", 0))
                + int(live.get("unavailable", 0)),
                visited,
            )

            out_csv = Path(str(live.get("output_csv") or ""))
            self.assertTrue(out_csv.exists(), f"CSV de sonda F9 ausente: {out_csv}")
            self.assertTrue(out_csv.read_bytes().startswith(b"\xef\xbb\xbf"))
            with out_csv.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f, delimiter=";")
                self.assertEqual(list(reader.fieldnames or []), COLUMNS)
                rows = list(reader)
                self.assertEqual(len(rows), int(live.get("total_unique", 0)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
