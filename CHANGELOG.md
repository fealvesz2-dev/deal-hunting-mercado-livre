# Changelog

## [0.2.0] - Em desenvolvimento
### Adicionado
- **Feature 8 — Descoberta Dinâmica de Paginação:**
  - `scripts/extract_poly_cards.js` agora inspeciona `.andes-pagination` (`.andes-pagination__page-count` e botões/links `.andes-pagination__button`) retornando `total_pages_detected` e `pagination_source` em `meta`, sem alterar as 10 chaves anteriores nem os 14 campos de card.
  - `scripts/collect_ofertas.py` atualizado com modo dinâmico como comportamento padrão (`--pages` opcional com `default=None`, `resolve_target_pages`, `format_pagination_summary`, callback `on_pagination_detected`, teto automático `min(N, total_pages_detected)` quando `--pages N` excede o total disponível, fallback seguro via `next_url` com teto `MAX_DYNAMIC_FALLBACK_PAGES = 50` e telemetria de paginação).
  - Exibição direta pré-navegação informando o total disponível e a relação de páginas a navegar (ex.: `Paginacao /ofertas: 20 paginas disponiveis | Navegando 03/20 paginas.`).
- **Feature 8 de testes (`tests/test_f8_paginacao_dinamica.py`):**
  - Validação unitária e determinística offline (mocks) cobrindo `resolve_target_pages`, `format_pagination_summary`, modo dinâmico padrão (`pages=None`), ordem de notificação pré-navegação, override arbitrário (`--pages 3`), teto automático (`--pages 25` → `explicit_capped`), fallback via `next_url`, página única e parada antecipada sem `next_url`.
  - Integração na suíte em cascata *fail-fast* (`F1 → F8`) em `tests/run_tests.py` e `tests/cascade_context.py`, com `--feature f8`, `--upto f8`, validação da telemetria ao vivo de paginação em `/ofertas` (reutilizando a sessão única) e artefatos em `data/tests/f8/`.

- **Feature 9 — Validação e Correção de Dados na Página do Produto (PDP):**
  - `scripts/extract_product_page.js`: extrator DOM assíncrono da PDP do Mercado Livre com espera ativa por `.ui-pdp-title`/`.ui-pdp-price`, isolamento de carrosséis/outros vendedores e filtragem de widgets de assinatura (`"Plano Sempre Novo"`), extraindo `primary_offer`, `buybox_offers` (`"no Pix"`), título completo, vendedor, selos, cupom, frete, avaliação e volume vendido.
  - `scripts/validate_ofertas_pdp.py`: validação e reconciliação anúncio por anúncio dos lotes `data/raw/` mantendo estritamente o contrato de 19 colunas em `data/processed/` (`reconcile_row_with_pdp`, recuperação de centavos ocultos e divergências reais de título/preço/desconto/parcelamento/cupom/frete/avaliação/vendas/selo, equivalência semântica anti-falso-positivo, preservação de dados em anúncios indisponíveis, escrita atômica incremental, exibição `antes -> depois` por iteração e retomada via `--offset`/`--limit`).
  - `scripts/collect_ofertas.py`: integração no fluxo principal `--process` reutilizando a mesma sessão `ChromeDevToolsMcpClient` e a mesma aba aberta no Chrome (`mcp_client` + `page_id` compartilhados entre coleta `/ofertas` e validação PDP, exigindo apenas 1 permissão no navegador), além das flags `--pdp-limit N` e `--no-validate-pdp` (mantendo `scripts/process_ofertas.py` intacto).
- **Feature 9 de testes (`tests/test_f9_validacao_pdp.py`):**
  - Cobertura determinística offline (6 testes) executando o próprio `scripts/extract_product_page.js` em Node.js contra fixtures DOM sintéticas (filtragem de `"Plano Sempre Novo"`, seleção de `buybox_offers` `"no Pix"`, isolamento de carrosséis/outros vendedores e detecção de indisponibilidade), regras de `reconcile_row_with_pdp` e travas de `SCHEMA_DADOS.md`, equivalência semântica anti-falso-positivo (preservação de `selo_oferta` em ajuste exclusivo de centavos), pipeline `validate_and_process_snapshots` (`--limit`/`--offset`, CSV `UTF-8-SIG` de 19 colunas e retomada em `PdpAntiBotError`) e validação da sessão/aba única em `collect_ofertas.py --process`.
  - Integração na suíte em cascata *fail-fast* (`F1 → F9`) em `tests/run_tests.py` e `tests/cascade_context.py`, com `--feature f9`, `--upto f9`, `--pdp-sample` (padrão `3`), compartilhamento de uma única instância `ChromeDevToolsMcpClient` do início da `F1` até a validação PDP ao vivo na `F9` e artefatos em `data/tests/f9/`.

### Alterado
- `tests/test_f3_navegacao_paginacao.py`: removido o teto hardcoded `20` na validação de `next_url`, passando a usar `meta.get("total_pages_detected")` dinamicamente; adicionados parâmetros opcionais `mcp_client` e `close_tab_on_exit` em `run_f3_navigation` para permitir compartilhamento da mesma instância MCP na cascata completa `F1 → F9`.

## [0.1.0] - 2026-12-06
### Adicionado
- Estrutura inicial AI-ready do repositório (Antigravity + Codex).
- Plugin nativo do workspace para o MCP `chrome-devtools` (`.agent/plugins/chrome-devtools/`) e espelho em `.codex/config.toml`, com conexão e inspeção da página de ofertas do Mercado Livre validadas.
- Especificação completa do schema de dados da v0.1.0 em `docs/SCHEMA_DADOS.md` (19 colunas, regras de padronização e validação manual).
- Pipeline completo de extração e processamento de `/ofertas`: `scripts/collect_ofertas.py` (navegação ao vivo via Chrome MCP `--autoConnect`, `--delay 2.0`, detecção de `/web-risk-verification/logged`), `scripts/extract_poly_cards.js`, `scripts/mcp_chrome_client.py` e `scripts/process_ofertas.py` (CSV de 19 colunas com deduplicação e validação automática).
- Suíte de testes específica para `/ofertas` (`tests/run_tests.py`, `tests/test_ofertas_navegacao.py`, `tests/README.md`) com comprovação visual no terminal, validação de abrangência (`48` orgânicos/página) e amostra arbitrária para conferimento manual.
- Coletas de 10 páginas validadas em `data/raw/` e `data/processed/`.
- Suíte modular em cascata *fail-fast* iniciada com a Feature 1 (`tests/test_f1_conexao_mcp.py` e `tests/cascade_context.py`), persistência de artefatos de teste em `data/tests/` e suporte a `--feature f1` com padrão `--pages 3` em `tests/run_tests.py`.
- Feature 2 de testes (`tests/test_f2_extracao_dom.py`) validando extração DOM de `/ofertas` (metadados, grade, 14 campos por card e seletores ativos), suporte a `--feature f2` e `--upto f2` com cascata `F1 → F2` reaproveitando snapshot e artefatos em `data/tests/f2/`.
- Feature 3 de testes (`tests/test_f3_navegacao_paginacao.py`) validando navegação multi-página (`1..N`), controle de ritmo (`--delay 2.0`), renovação orgânica e artefatos em `data/tests/f3/`, com suporte a `--feature f3`, `--upto f3`, parâmetro opcional `telemetry` em `scripts/collect_ofertas.py` e execução da cascata `F1 → F2 → F3` em sessão única de produção (1 permissão no Chrome).
- Feature 4 de testes (`tests/test_f4_persistencia_raw.py`) validando nomenclatura, integridade JSON e imutabilidade em `data/raw/` (`FileExistsError` + preservação SHA-256) via helper `save_raw_snapshot` extraído em `scripts/collect_ofertas.py`, com suporte a `--feature f4`, `--upto f4` na cascata *fail-fast* e artefatos em `data/tests/f4/`.
- Feature 5 de testes (`tests/test_f5_processamento_csv.py`) validando parsers unitários, schema CSV de 19 colunas (`UTF-8-SIG`, `;`), deduplicação por `id_anuncio`, consistência numérica e higienização de `link_anuncio` via `scripts/process_ofertas.py`, com suporte a `--feature f5`, `--upto f5` na cascata *fail-fast* e artefatos em `data/tests/f5/`.
- Feature 6 de testes (`tests/test_f6_e2e_auditoria.py`) fechando a cascata *fail-fast* `F1 → F6` em sessão única de produção, validando rastreabilidade 1:1 `raw → CSV`, abrangência consolidada com detecção de páginas degradadas (fallback sem preço `"no Pix"` nos orgânicos via coluna `Pix(Org)`), amostra automática de `3%` dos cards explorados e artefatos em `data/tests/f6/`, com padrão da suíte atualizado para `--pages 5`.
- Detecção e retry automático de páginas degradadas (fallback sem preço `"no Pix"` nos orgânicos) em `scripts/collect_ofertas.py` (`count_pix_organic_cards`, `is_degraded_pix_page`, flag `--max-retries` com padrão `2` respeitando `--delay`, metadados `pix_organic_cards`/`degraded_retries_used`/`degraded_recovered` e telemetria `degraded_retries_by_page`).
- Feature 7 de testes (`tests/test_f7_retry_degradada.py`) fechando a cascata *fail-fast* `F1 → F7`, com validação determinística offline (mocks) dos 5 cenários de detecção/retry de páginas degradadas em `scripts/collect_ofertas.py`, exibição da telemetria ao vivo `degraded_retries_by_page`, suporte a `--feature f7`/`--upto f7` e artefatos em `data/tests/f7/`.
- Documentação principal preenchida em `README.md` com objetivo da v0.1.0, pré-requisitos (`--autoConnect`), estrutura do repositório, comandos de coleta/processamento e guia rápido da suíte `F1 → F7`.

- **Feature 9 — Validação e Correção de Dados na Página do Produto (PDP):**
  - `scripts/extract_product_page.js`: extrator DOM assíncrono da PDP do Mercado Livre com espera ativa por `.ui-pdp-title`/`.ui-pdp-price`, isolamento de carrosséis/outros vendedores e filtragem de widgets de assinatura (`"Plano Sempre Novo"`), extraindo `primary_offer`, `buybox_offers` (`"no Pix"`), título completo, vendedor, selos, cupom, frete, avaliação e volume vendido.
  - `scripts/validate_ofertas_pdp.py`: validação e reconciliação anúncio por anúncio dos lotes `data/raw/` mantendo estritamente o contrato de 19 colunas em `data/processed/` (`reconcile_row_with_pdp`, recuperação de centavos ocultos e divergências reais de título/preço/desconto/parcelamento/cupom/frete/avaliação/vendas/selo, equivalência semântica anti-falso-positivo, preservação de dados em anúncios indisponíveis, escrita atômica incremental, exibição `antes -> depois` por iteração e retomada via `--offset`/`--limit`).
  - `scripts/collect_ofertas.py`: integração no fluxo principal `--process` reutilizando a mesma sessão `ChromeDevToolsMcpClient` e a mesma aba aberta no Chrome (`mcp_client` + `page_id` compartilhados entre coleta `/ofertas` e validação PDP, exigindo apenas 1 permissão no navegador), além das flags `--pdp-limit N` e `--no-validate-pdp` (mantendo `scripts/process_ofertas.py` intacto).

### Alterado
- Configuração do MCP `chrome-devtools` (`.agent/plugins/chrome-devtools/mcp_config.json` e `.codex/config.toml`) atualizada com `--autoConnect` para anexação à instância local do Chrome autenticada, validando paginação de ofertas (páginas 1 a 3) e páginas de produto sem bloqueio anti-bot.

### Corrigido
- Critério de abrangência orgânica em `tests/test_ofertas_navegacao.py` e `tests/run_tests.py` ajustado para faixa `45..48` orgânicos por página (mantendo a exigência de `total_cards == grid_items_count`), refletindo variações naturais da grade do Mercado Livre.
- Higiene técnica para fechamento da v0.1.0: removidos 4 imports não utilizados (`ruff`) e aplicados 3 ajustes de tipagem estática (`mypy`) em `tests/`, além da atualização dos comandos e instruções offline em `tests/README.md` e `GEMINI.md`.

### Removido
- Arquivo `.agent/mcp.json`, substituído pelo plugin nativo do workspace.
