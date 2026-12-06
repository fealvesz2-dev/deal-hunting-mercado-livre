# deal-hunting-mercado-livre

Automação da pesquisa, extração e estruturação de ofertas da página oficial do Mercado Livre (`https://www.mercadolivre.com.br/ofertas#nav-header`), consolidando os dados contextuais dos anúncios em arquivos CSV de 19 colunas (`data/processed/`).

## Pré-requisitos

- **Python 3.12+** (biblioteca padrão)
- **Node.js** (necessário para o servidor MCP `chrome-devtools` e verificação de sintaxe JS)
- **Google Chrome 144+** aberto, **autenticado** na conta do Mercado Livre e com depuração remota habilitada em `chrome://inspect/#remote-debugging` (anexação via `--autoConnect`)

## Estrutura do Repositório

- `scripts/`: coletor ao vivo (`collect_ofertas.py`), cliente MCP (`mcp_chrome_client.py`), extrator DOM (`extract_poly_cards.js`) e processador offline (`process_ofertas.py`)
- `tests/`: suíte modular em cascata *fail-fast* (`F1 → F7`) e runner visual (`run_tests.py`) — ver [tests/README.md](tests/README.md)
- `docs/`: especificação do schema de 19 colunas ([docs/SCHEMA_DADOS.md](docs/SCHEMA_DADOS.md)) e estado atual do projeto ([docs/CONTEXT.md](docs/CONTEXT.md))
- `data/raw/`: snapshots JSON brutos por página (**imutáveis**, nunca sobrescritos)
- `data/processed/`: CSVs processados (`UTF-8-SIG`, delimitador `;`, decimal `.`)
- `data/tests/`: artefatos isolados gerados pela suíte de testes (`f1/`..`f7/`)

## Como Executar

### 1. Coleta ao vivo no Chrome

```powershell
python scripts/collect_ofertas.py --delay 2.0 --max-retries 2 --process
```

- `--pages`: quantidade arbitrária de páginas a coletar (opcional; padrão dinâmico detectando todas as páginas disponíveis em `/ofertas`, com limite automático ao total real quando excedido)
- `--delay`: pausa em segundos entre páginas (padrão `2.0`)
- `--max-retries`: tentativas automáticas ao detectar página degradada sem preço `"no Pix"` nos cards orgânicos (padrão `2`; `0` desativa)
- `--process`: gera automaticamente o CSV em `data/processed/` ao concluir a coleta

### 2. Processamento offline (JSON bruto → CSV)

```powershell
python scripts/process_ofertas.py --inputs "data/raw/ofertas_ml_YYYY-MM-DD_HHMM_p*.json" --output "data/processed/ofertas_ml_YYYY-MM-DD_HHMM.csv"
```

### 3. Suíte de testes (`F1 → F7`)

- Cascata completa ao vivo no Chrome (padrão `--pages 5 --delay 2.0`):
  ```powershell
  python tests/run_tests.py
  ```
- Execução isolada por feature (`f1..f3` ao vivo; `f4..f7` offline):
  ```powershell
  python tests/run_tests.py --feature f7
  ```
- Cascata parcial *fail-fast* (`--upto f2` até `--upto f7`):
  ```powershell
  python tests/run_tests.py --upto f4
  ```
- Revalidação offline do lote mais recente em `data/raw/`:
  ```powershell
  python tests/run_tests.py --offline
  ```

## Documentação Adicional

- [Schema de Dados (19 colunas)](docs/SCHEMA_DADOS.md)
- [Guia Detalhado da Suíte de Testes](tests/README.md)
- [Contexto e Estado do Projeto](docs/CONTEXT.md)
- [Histórico de Alterações](CHANGELOG.md)
