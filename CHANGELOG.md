# Changelog

## [0.1.0] - Em desenvolvimento
### Adicionado
- Estrutura inicial AI-ready do repositório (Antigravity + Codex).
- Plugin nativo do workspace para o MCP `chrome-devtools` (`.agent/plugins/chrome-devtools/`) e espelho em `.codex/config.toml`, com conexão e inspeção da página de ofertas do Mercado Livre validadas.
- Especificação completa do schema de dados da v0.1.0 em `docs/SCHEMA_DADOS.md` (19 colunas, regras de padronização e validação manual).

### Alterado
- Configuração do MCP `chrome-devtools` (`.agent/plugins/chrome-devtools/mcp_config.json` e `.codex/config.toml`) atualizada com `--autoConnect` para anexação à instância local do Chrome autenticada, validando paginação de ofertas (páginas 1 a 3) e páginas de produto sem bloqueio anti-bot.

### Removido
- Arquivo `.agent/mcp.json`, substituído pelo plugin nativo do workspace.
