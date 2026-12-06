# deal-hunting-mercado-livre

## Objetivo
Automatizar a pesquisa, extração e estruturação de ofertas publicadas nos últimos 7 dias na página oficial de ofertas do Mercado Livre (mercadolivre.com.br/ofertas), consolidando os dados contextuais dos anúncios em arquivos .CSV (data/processed/) validados manualmente na versão inicial (v0.1.0)

## Como Trabalhar Aqui
1. Antes de propor mudanças grandes, leia `docs/CONTEXT.md`.
2. Realizar execução de acordo com a chamada do usuário no chat e realizar o processo de pesquisa.
3. Estilo de explicação é um Executador (direto ao ponto, focado na execução sem rodeios, mas mantendo a descrição das mudanças, porque mudaram e como validar e testar) e o idioma é Português-BR para tudo
4. O que o agente nunca deve fazer: Acessar pastas e arquivos fora do repositório atual sem a permissão explícita do usuário. Caso seja necessário ele deve pedir permissão ao usuário; Inventar dados não reais; Não validar equivalência dos dados coletados com os dados dos anúncios

## Versionamento e Sessões Paralelas
- **Branches:** `main` estável; tarefas isoladas em branches (`feat/`, `fix/`, `docs/`).
- **Arquivos compartilhados:** Não editar `docs/CONTEXT.md` nem `CHANGELOG.md` em sessões paralelas; atualizar apenas na `main` após o merge.
- **GitHub**: publicação do versionamento git no projeto https://github.com/fealvesz2-dev/deal-hunting-mercado-livre.git
- **Merge e publicação após aprovação:** Toda vez que uma alteração for testada e validada pelo agente e pelo usuário, resultando em aprovação conforme o comportamento esperado, realizar o merge na `main`, atualizar `docs/CONTEXT.md` e `CHANGELOG.md` (quando aplicável) e publicar no GitHub (`git push origin main`).

## Mapa do Projeto
- Estado atual e próximo passo: `docs/CONTEXT.md`
- Habilidades disponíveis: `.agent/skills/`
- Changelog do projeto: `CHANGELOG.md`

## Regras de Dados (Excel e CSV)
- Os arquivos originais (`.xlsx`, `.xls`, `.csv`) ficam em `data/raw/` e **nunca** devem ser sobrescritos; salve resultados em `data/processed/`.
- Antes de escrever scripts que manipulam os dados, consulte `docs/SCHEMA_DADOS.md`.
- Não tente ler arquivos `.xlsx`, `.xls` ou `.csv` diretamente no contexto; use scripts para inspecionar cabeçalhos, amostras ou processar os dados.

## Comandos de Execução, Verificação e Testes
- **Verificação de sintaxe / build** (sem etapa de build tradicional — Python stdlib + JS injetado):
  - Sintaxe Python: `python -m py_compile scripts/collect_ofertas.py scripts/process_ofertas.py scripts/mcp_chrome_client.py tests/run_tests.py tests/cascade_context.py tests/test_ofertas_navegacao.py tests/test_f1_conexao_mcp.py tests/test_f2_extracao_dom.py tests/test_f3_navegacao_paginacao.py tests/test_f4_persistencia_raw.py tests/test_f5_processamento_csv.py tests/test_f6_e2e_auditoria.py tests/test_f7_retry_degradada.py`
  - Sintaxe JS: `node -e "const fs=require('fs'); new Function('return (' + fs.readFileSync('scripts/extract_poly_cards.js','utf8') + ')');"`
  - Lint: `ruff check scripts tests`
  - Tipagem: `$env:MYPYPATH="scripts;tests"; mypy --explicit-package-bases scripts tests`
- **Execução da aplicação:**
  - Coleta ao vivo (opcional `--process` para gerar CSV): `python scripts/collect_ofertas.py --pages 10 --delay 2.0 --max-retries 2 [--process]`
  - Processamento offline para CSV: `python scripts/process_ofertas.py --inputs "data/raw/ofertas_ml_YYYY-MM-DD_HHMM_p*.json" --output "data/processed/ofertas_ml_YYYY-MM-DD_HHMM.csv"`
- **Suíte de testes (`tests/run_tests.py`):**
  - Cascata completa ao vivo no Chrome (`F1 → F7`, padrão `--pages 5 --delay 2.0`): `python tests/run_tests.py`
  - Execução isolada por feature: `python tests/run_tests.py --feature f1` | `f2` | `f3` | `f4` | `f5` | `f6` | `f7` (`f4..f7` rodam offline; `f1..f3` ao vivo)
  - Cascata parcial *fail-fast* ao vivo: `python tests/run_tests.py --upto f2` | `f3` | `f4` | `f5` | `f6` | `f7`
  - Revalidação offline do lote mais recente em `data/raw/`: `python tests/run_tests.py --offline`
