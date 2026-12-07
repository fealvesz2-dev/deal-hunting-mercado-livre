# Suíte de Testes (`tests/`)

Teste específico para validar a **página de ofertas do Mercado Livre** (`https://www.mercadolivre.com.br/ofertas#nav-header`).

## Pré-requisitos (para execução ao vivo)
1. Google Chrome (144+) aberto e **autenticado** na sua conta do Mercado Livre.
2. Depuração remota habilitada em `chrome://inspect/#remote-debugging`.
3. Ao executar no PowerShell, clique em **Permitir** caso o Chrome exiba o pedido de conexão.

---

## Como executar (jeito mais fácil)

No terminal (PowerShell), dentro da pasta do projeto:

```powershell
python tests/run_tests.py
```

O script executa a suíte completa em **cascata fail-fast (F1 → F2 → F3 → F4 → F5 → F6 → F7 → F8 → F9)** (iniciando pela **Feature 1: Conexão MCP e Sessão Autenticada**, seguindo pelo coletor principal `scripts/collect_ofertas.py` com `--delay 2.0`, `--pages 5` e `--pdp-sample 3` por padrão em **sessão única no Chrome**, validando extração DOM, navegação, persistência imutável, processamento CSV de 19 colunas, rastreabilidade E2E + detecção de página degradada + auditoria manual, retry automático, descoberta dinâmica de paginação e validação/correção real na página do produto), abre uma aba dedicada no seu Chrome, navega pelas páginas `1` a `5` de `/ofertas` em tempo real, valida a amostra de anúncios na PDP sem pedir nova permissão, fecha as abas ao concluir e imprime a **comprovação visual completa**:
1. **Checklist dos testes** (`[OK]` / `[FALHA]`) e tempo de execução por estágio.
2. **Tabela de abrangência por página** (`Total`, `Organicos`, `Patrocinados`, `Ineditos(Org)`, `Pix(Org)`, `Anti-bot` e `Status`).
3. **Amostra arbitrária** (`3%` dos cards explorados por padrão, ajustável via `--sample N`) com título, preço e link direto para conferimento manual.
4. **Sugestões de auditoria manual**.

---

## Execução por Feature (Isolada ou Cascata)

### Feature 1 (F1): Conexão Chrome MCP e Sessão Autenticada
Executar apenas a Feature 1 ao vivo (salva artefato em `data/tests/f1/`):
```powershell
python tests/run_tests.py --feature f1
```

Ou via `unittest` diretamente:
```powershell
python -m unittest tests/test_f1_conexao_mcp.py -v
```

### Feature 2 (F2): Extração DOM da Página (`/ofertas`)
Executar apenas a Feature 2 isolada ao vivo (salva artefato em `data/tests/f2/`):
```powershell
python tests/run_tests.py --feature f2
```

Ou via `unittest` diretamente:
```powershell
python -m unittest tests/test_f2_extracao_dom.py -v
```

Executar a cascata **F1 → F2** (reaproveitando o snapshot da F1):
```powershell
python tests/run_tests.py --upto f2
```

### Feature 3 (F3): Navegação Multi-Página e Controle de Ritmo (`/ofertas`)
Executar apenas a Feature 3 isolada ao vivo (padrão `--pages 5`, `--delay 2.0`; salva artefato em `data/tests/f3/`):
```powershell
python tests/run_tests.py --feature f3
```

Ou com mais páginas (ex.: 10 páginas):
```powershell
python tests/run_tests.py --feature f3 --pages 10 --delay 2.0
```

Ou via `unittest` diretamente:
```powershell
python -m unittest tests/test_f3_navegacao_paginacao.py -v
```

Executar a cascata **F1 → F2 → F3** em **sessão única de produção** (1 única permissão no Chrome e 1 única passagem pelas páginas `1..N`, com validação *fail-fast*):
```powershell
python tests/run_tests.py --upto f3
```

### Feature 4 (F4): Persistência Imutável (`data/raw/`)
Executar apenas a Feature 4 isolada (offline sobre o último lote de `data/raw/` usando diretório isolado de sonda em `data/tests/f4/`):
```powershell
python tests/run_tests.py --feature f4
```

Ou via `unittest` diretamente:
```powershell
python -m unittest tests/test_f4_persistencia_raw.py -v
```

Executar a cascata **F1 → F2 → F3 → F4** em sessão única de produção:
```powershell
python tests/run_tests.py --upto f4
```

### Feature 5 (F5): Processamento e Schema CSV (19 Colunas)
Executar apenas a Feature 5 isolada (offline sobre o último lote de `data/raw/`, gerando CSV isolado em `data/tests/f5/`):
```powershell
python tests/run_tests.py --feature f5
```

Ou via `unittest` diretamente:
```powershell
python -m unittest tests/test_f5_processamento_csv.py -v
```

Executar a cascata **F1 → F2 → F3 → F4 → F5** em sessão única de produção:
```powershell
python tests/run_tests.py --upto f5
```

### Feature 6 (F6): Fluxo E2E e Auditoria Manual
Executar apenas a Feature 6 isolada (offline sobre o último lote de `data/raw/` e seu CSV em `data/processed/` ou sonda em `data/tests/f6/`, validando rastreabilidade `raw → CSV`, detecção de páginas degradadas sem preço `"no Pix"` nos orgânicos e amostra padrão de `3%` dos cards):
```powershell
python tests/run_tests.py --feature f6
```

Personalizando o tamanho da amostra de auditoria manual:
```powershell
python tests/run_tests.py --feature f6 --sample 5
```

Ou via `unittest` diretamente:
```powershell
python -m unittest tests/test_f6_e2e_auditoria.py -v
```

Executar a cascata **F1 → F2 → F3 → F4 → F5 → F6** em sessão única de produção:
```powershell
python tests/run_tests.py --upto f6
```

### Feature 7 (F7): Retry Automático de Páginas Degradadas
Executar apenas a Feature 7 isolada (100% offline/determinística com mocks, validando os 5 cenários de retry em `scripts/collect_ofertas.py` e salvando artefato em `data/tests/f7/`):
```powershell
python tests/run_tests.py --feature f7
```

Ou via `unittest` diretamente:
```powershell
python -m unittest tests/test_f7_retry_degradada.py -v
```

Executar a cascata **F1 → F2 → F3 → F4 → F5 → F6 → F7** em sessão única de produção:
```powershell
python tests/run_tests.py --upto f7
```

### Feature 8 (F8): Descoberta Dinâmica de Paginação (`/ofertas`)
Executar apenas a Feature 8 isolada (100% offline/determinística com mocks, validando helpers, modo dinâmico padrão, override arbitrário, teto automático, fallback via `next_url`, página única e parada antecipada, salvando artefato em `data/tests/f8/`):
```powershell
python tests/run_tests.py --feature f8
```

Ou via `unittest` diretamente:
```powershell
python -m unittest tests/test_f8_paginacao_dinamica.py -v
```

Executar a cascata parcial **F1 → F2 → F3 → F4 → F5 → F6 → F7 → F8** em sessão única de produção:
```powershell
python tests/run_tests.py --upto f8
```

### Feature 9 (F9): Validação e Correção na Página do Produto (PDP)
Executar apenas a Feature 9 isolada (100% offline/determinística com Node.js e mocks, validando o extrator JS real `extract_product_page.js`, reconciliação e travas de schema, equivalência semântica anti-falso-positivo, pipeline CSV/anti-bot e sessão/aba única de produção, salvando artefato em `data/tests/f9/`):
```powershell
python tests/run_tests.py --feature f9
```

Ou via `unittest` diretamente:
```powershell
python -m unittest tests/test_f9_validacao_pdp.py -v
```

Executar a cascata completa **F1 → F2 → F3 → F4 → F5 → F6 → F7 → F8 → F9** em sessão única real no Chrome (equivalente a `python tests/run_tests.py`, personalizando a amostra PDP ao vivo via `--pdp-sample`):
```powershell
python tests/run_tests.py --upto f9 --pdp-sample 3
```

### Artefatos de Teste (`data/tests/`)
Cada execução ao vivo salva o snapshot/relatório bruto da feature no diretório dedicado `data/tests/<feature>/` (ex.: `data/tests/f1/f1_conexao_mcp_YYYY-MM-DD_HHMMSS.json`), sem sobrescrever arquivos existentes e sem poluir `data/raw/`.

---

## Opções úteis

Rodar a cascata completa com 10 páginas (ou a quantidade desejada):
```powershell
python tests/run_tests.py --pages 10 --sample 10 --delay 2.0
```

Testar rapidamente 3 páginas ao vivo com pausa maior entre páginas (evita rate limit):
```powershell
python tests/run_tests.py --pages 3 --delay 3.0
```

> **Nota sobre verificação humana (`/web-risk-verification/logged`):** se o Mercado Livre solicitar verificação humana por ritmo/volume mesmo na conta autenticada, o script **mantém a aba aberta** no Chrome para você concluir o desafio manualmente antes de rodar novamente.

Rodar ao vivo e salvar também os snapshots JSON em `data/raw/` (sem sobrescrever):
```powershell
python tests/run_tests.py --save-raw
```

Revalidar offline o lote mais recente já salvo em `data/raw/` (sem abrir o Chrome):
```powershell
python tests/run_tests.py --offline
```

Executar apenas os módulos offline diretamente via `unittest` (sem abrir o Chrome; note que `unittest discover -s tests` incluiria `F1..F3`, que disparam sondagem ao vivo):
```powershell
python -m unittest tests/test_f4_persistencia_raw.py tests/test_f5_processamento_csv.py tests/test_f6_e2e_auditoria.py tests/test_f7_retry_degradada.py tests/test_f8_paginacao_dinamica.py tests/test_f9_validacao_pdp.py tests/test_ofertas_navegacao.py -v
```

---

## O que `test_ofertas_navegacao.py` valida
- **Autenticação e anti-bot:** URL em `/ofertas`, ausência de `/captcha/`, `web-risk-verification` e `/gz/account-verification`, além de `meta.authenticated == True`.
- **Navegação sequencial (`1..N`):** ordem contínua, `next_url` apontando para `page={p+1}` e renovação real dos anúncios orgânicos por página.
- **Abrangência por página:** captura integral dos `45 a 48` anúncios orgânicos por página + patrocinados (`0`, `3` ou `6`), correspondência `total_cards == grid_items_count` e integridade mínima de cada card (`id_anuncio`, `produto`, `valor_para > 0`, `link_anuncio`).
- **Coleta arbitrária:** sorteio de 1 anúncio por página para conferimento manual rápido.
