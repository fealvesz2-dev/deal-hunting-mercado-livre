# Contexto do Projeto

## Meta da v0.1.0
O resultado mínimo da primeira versão (v0.1.0) é uma tabela processada com os dados reais dos anúncios, validada com equivalência e comparação dos dados preenchidos com dados reais dos anúncios.

## Decisões e Restrições Atuais
- Se limite em ações executadas por você para fazer a busca das ofertas de produtos. Faça a busca na página de ofertas [https://www.mercadolivre.com.br/ofertas#nav-header](https://www.mercadolivre.com.br/ofertas#nav-header). Escrole toda aba de produto e navegue pela quantidade de páginas que o usuário solicitar, entretanto, avalie o processamento necessário para executar caso seja solicitado muitas páginas e proponha entregas parciais.
- **Ambiente MCP validado:** Servidor `chrome-devtools` configurado como plugin nativo do workspace (`.agent/plugins/chrome-devtools/`) e espelhado em `.codex/config.toml` com `--autoConnect` (anexação automática à instância local do Chrome 144+ com `chrome://inspect/#remote-debugging` habilitado).
- **Estrutura validada da página de ofertas:** A página 1 carrega normalmente sem `/gz/account-verification`, com 54 cards `.poly-card` já presentes no DOM inicial (o scroll completo apenas carrega imagens *lazy*) e paginação `.andes-pagination` (`?page=1` a `?page=20`).
- **Navegação autenticada validada:** Com `--autoConnect` anexado à instância local do Chrome autenticada pelo usuário, a paginação de ofertas (`?page=1` → `?page=2` → `?page=3`, 54 cards por página) e a abertura de páginas de produto funcionaram sem bloqueio anti-bot/CAPTCHA.
- **Schema v0.1.0 definido:** Especificado em `docs/SCHEMA_DADOS.md` com 19 colunas (`UTF-8-SIG`, `;`, decimal `.`, nulos `""`, `quantidade_vendida` + `quantidade_vendida_min`).
- **Pipeline v0.1.0 entregue e validado:**
  - Coletor ao vivo (`scripts/collect_ofertas.py`) via cliente MCP (`scripts/mcp_chrome_client.py`) e extrator DOM (`scripts/extract_poly_cards.js`), com pausa padrão de `--delay 2.0` segundos entre páginas, detecção diferenciada de `/web-risk-verification/logged` (mantendo a aba aberta para resolução manual) e opção `--process`.
  - Processador offline (`scripts/process_ofertas.py`) com limpeza, deduplicação por `id_anuncio`, validação de consistência e amostra arbitrária para auditoria manual.
  - Suíte de testes específica de `/ofertas` (`tests/run_tests.py` + `tests/test_ofertas_navegacao.py` + `tests/README.md`) com comprovação visual no terminal, validando autenticação, paginação, abrangência completa (`48` orgânicos por página + patrocinados) e lotes salvos em `data/raw/` e `data/processed/`.
  - Evolução modular em cascata *fail-fast* da suíte (`tests/cascade_context.py` + `tests/run_tests.py` com padrão `--pages 3` e artefatos em `data/tests/`): Feature 1 isolada (`tests/test_f1_conexao_mcp.py`, `--feature f1`) validando conexão Chrome MCP (`--autoConnect`), ferramentas obrigatórias e sessão autenticada; Feature 2 isolada (`tests/test_f2_extracao_dom.py`, `--feature f2`, `--upto f2`) validando contrato de `meta`, abrangência da grade e 14 campos de `extract_poly_cards.js`; Feature 3 isolada (`tests/test_f3_navegacao_paginacao.py`, `--feature f3`, `--upto f3`) validando sequência `1..N`, delay real e renovação orgânica, com cascata `F1 → F2 → F3` em **sessão única de produção** (1 permissão no Chrome) alimentada pelo parâmetro opcional `telemetry` em `scripts/collect_ofertas.py`.

## Próximo Passo Imediato
Concluir a suíte modular em cascata (Feature 4: persistência imutável em `data/raw/`, Feature 5: processamento/schema CSV de 19 colunas e Feature 6: fluxo E2E + auditoria manual) e, em seguida, consolidar a janela histórica dos últimos 7 dias a partir das coletas diárias em `data/processed/` para a próxima versão.
