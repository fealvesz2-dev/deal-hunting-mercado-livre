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
