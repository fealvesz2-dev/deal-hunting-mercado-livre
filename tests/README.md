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

O script executa diretamente o coletor principal (`scripts/collect_ofertas.py` com `--delay 2.0` por padrão), abre uma aba dedicada no seu Chrome, navega pelas páginas `1` a `10` de `/ofertas` em tempo real, fecha a aba ao concluir e imprime uma **comprovação visual completa**:
1. **Checklist dos testes** (`[OK]` / `[FALHA]`) e tempo de execução.
2. **Tabela de abrangência por página** (`Total`, `Organicos`, `Patrocinados`, `Ineditos(Org)`, `Anti-bot` e `Status`).
3. **Amostra arbitrária** (10 anúncios sorteados, 1 por página) com título, preço e link direto para conferimento manual.
4. **Sugestões de auditoria manual**.

---

## Opções úteis

Testar rapidamente apenas 3 páginas ao vivo com pausa maior entre páginas (evita rate limit):
```powershell
python tests/run_tests.py --pages 3 --sample 3 --delay 3.0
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

Executar o runner padrão do Python (`unittest` offline sobre o último lote):
```powershell
python -m unittest discover -s tests -v
```

---

## O que `test_ofertas_navegacao.py` valida
- **Autenticação e anti-bot:** URL em `/ofertas`, ausência de `/captcha/`, `web-risk-verification` e `/gz/account-verification`, além de `meta.authenticated == True`.
- **Navegação sequencial (`1..N`):** ordem contínua, `next_url` apontando para `page={p+1}` e renovação real dos anúncios orgânicos por página.
- **Abrangência por página:** captura integral dos `45 a 48` anúncios orgânicos por página + patrocinados (`0`, `3` ou `6`), correspondência `total_cards == grid_items_count` e integridade mínima de cada card (`id_anuncio`, `produto`, `valor_para > 0`, `link_anuncio`).
- **Coleta arbitrária:** sorteio de 1 anúncio por página para conferimento manual rápido.
