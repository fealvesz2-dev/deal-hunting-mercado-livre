# Contexto do Projeto

## Meta da v0.1.0
O resultado mínimo da primeira versão (v0.1.0) é uma tabela processada com os dados reais dos anúncios, validada com equivalência e comparação dos dados preenchidos com dados reais dos anúncios.

## Decisões e Restrições Atuais
- Se limite em ações executadas por você para fazer a busca das ofertas de produtos. Faça a busca na página de ofertas [https://www.mercadolivre.com.br/ofertas#nav-header](https://www.mercadolivre.com.br/ofertas#nav-header). Escrole toda aba de produto e navegue pela quantidade de páginas que o usuário solicitar, entretanto, avalie o processamento necessário para executar caso seja solicitado muitas páginas e proponha entregas parciais.
- **Ambiente MCP validado:** Servidor `chrome-devtools` configurado como plugin nativo do workspace (`.agent/plugins/chrome-devtools/`) e espelhado em `.codex/config.toml`.
- **Estrutura validada da página de ofertas:** A página 1 carrega normalmente sem `/gz/account-verification`, com 54 cards `.poly-card` já presentes no DOM inicial (o scroll completo apenas carrega imagens *lazy*) e paginação `.andes-pagination` (`?page=1` a `?page=20`).
- **Barreira anti-bot na paginação:** Navegar diretamente para `?page=2` acionou `/captcha/wall/web-risk-verification`. Como o `chrome-devtools-mcp` usa perfil persistente do Chrome, o usuário deve resolver o CAPTCHA (ou autenticar sua conta) manualmente na janela do navegador quando solicitado.

## Próximo Passo Imediato
Definir/revisar `docs/SCHEMA_DADOS.md` com base nos campos reais mapeados nos cards `.poly-card` (título, URL/ID, vendedor, avaliação/vendidos, preço anterior, preço atual, desconto %, condição/Pix, parcelamento, cupom, frete, variações, selo e flag de anúncio patrocinado) e executar a primeira coleta validada em `data/processed/` para a v0.1.0.
