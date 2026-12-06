# Contexto do Projeto

## Meta da v0.1.0
O resultado mínimo da primeira versão (v0.1.0) é uma tabela processada com os dados reais dos anúncios, validada com equivalência e comparação dos dados preenchidos com dados reais dos anúncios.

## Decisões e Restrições Atuais
- Se limite em ações executadas por você para fazer a busca das ofertas de produtos. Faça a busca na página de ofertas [https://www.mercadolivre.com.br/ofertas#nav-header](https://www.mercadolivre.com.br/ofertas#nav-header). Escrole toda aba de produto e navegue pela quantidade de páginas que o usuário solicitar, entretanto, avalie o processamento necessário para executar caso seja solicitado muitas páginas e proponha entregas parciais.
- **Ambiente MCP validado:** Servidor `chrome-devtools` configurado como plugin nativo do workspace (`.agent/plugins/chrome-devtools/`) e espelhado em `.codex/config.toml` com `--autoConnect` (anexação automática à instância local do Chrome 144+ com `chrome://inspect/#remote-debugging` habilitado).
- **Estrutura validada da página de ofertas:** A página 1 carrega normalmente sem `/gz/account-verification`, com 54 cards `.poly-card` já presentes no DOM inicial (o scroll completo apenas carrega imagens *lazy*) e paginação `.andes-pagination` (`?page=1` a `?page=20`).
- **Navegação autenticada validada:** Com `--autoConnect` anexado à instância local do Chrome autenticada pelo usuário, a paginação de ofertas (`?page=1` → `?page=2` → `?page=3`, 54 cards por página) e a abertura de páginas de produto funcionaram sem bloqueio anti-bot/CAPTCHA.
- **Schema v0.1.0 definido:** Especificado em `docs/SCHEMA_DADOS.md` com 19 colunas (`UTF-8-SIG`, `;`, decimal `.`, nulos `""`, `quantidade_vendida` + `quantidade_vendida_min`).

## Próximo Passo Imediato
Implementar o fluxo/script de extração a partir dos cards `.poly-card` (salvando snapshot bruto em `data/raw/` e CSV processado em `data/processed/`) e executar a primeira coleta controlada com auditoria manual de equivalência (mínimo 5 anúncios por página).
