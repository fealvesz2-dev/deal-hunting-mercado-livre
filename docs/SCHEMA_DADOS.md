# Estrutura dos Arquivos de Dados (v0.1.0)

Especificação oficial dos dados extraídos da página de ofertas do Mercado Livre (`https://www.mercadolivre.com.br/ofertas#nav-header`).

## Diretórios e Convenções
- **Diretório bruto (`data/raw/`):** snapshot bruto da coleta em JSON (`ofertas_ml_YYYY-MM-DD_HHMM.json`), **nunca** sobrescrito, usado para auditoria e reprocessamento.
- **Diretório processado (`data/processed/`):** arquivo consolidado em CSV (`ofertas_ml_YYYY-MM-DD.csv` ou `ofertas_ml_YYYY-MM-DD_HHMM.csv` quando houver múltiplas coletas no mesmo dia).
- **Frequência de atualização:** sob demanda (coleta manual via chat), com histórico diário para compor o recorte dos últimos 7 dias.
- **Encoding:** `UTF-8-SIG` (UTF-8 com BOM, compatível com Excel no Windows e Python/pandas).
- **Separador de colunas:** `;`
- **Separador decimal:** `.` (ex.: `194.90`, `4.9`).
- **Valores ausentes (nulos):** célula vazia (`""`) no CSV. Nunca preencher com valores inventados ou strings literais como `NULL`.
- **Recorte temporal ("últimos 7 dias"):** os cards de `/ofertas` não exibem data de publicação do anúncio. O campo `data_extracao` registra o snapshot da coleta, e a janela de 7 dias é controlada pelo histórico de extrações.

---

## Arquivo Processado: `ofertas_ml_YYYY-MM-DD.csv`

| # | Coluna | Tipo | Origem no DOM (`.poly-card`) | Regra / Exemplo |
| :---: | :--- | :--- | :--- | :--- |
| 1 | `data_extracao` | Data (`YYYY-MM-DD`) | Timestamp da execução | Data da coleta (ex.: `2026-12-06`). |
| 2 | `pagina` | Inteiro | Parâmetro da página atual | Número da página coletada (`1` a `20`). |
| 3 | `posicao` | Inteiro | Índice 1-based do card na página | Ordem do anúncio na página (`1` a `54`). |
| 4 | `id_anuncio` | Texto | `href` (`/p/MLB...` ou `wid=MLB...`) | Identificador único do produto/anúncio (ex.: `MLB54014512`). Usado para deduplicação entre páginas. |
| 5 | `produto` | Texto | `.poly-component__title` | Título exato exibido no card (ex.: `Roku Streaming Stick Para Tv Hd/fhd Controle Por Voz`). |
| 6 | `vendedor` | Texto | `.poly-component__seller` | Loja oficial ou vendedor exibido (ex.: `Apple`, `OXFORD por Mercado Livre`). Vazio se ausente. |
| 7 | `selo_oferta` | Texto | `.poly-component__poly-label` | Destaque/etiqueta do card (ex.: `OFERTA IMPERDÍVEL`, `LOJA OFICIAL APPLE`). Vazio se ausente. |
| 8 | `valor_de` | Decimal | `.andes-money-amount--previous` | Preço anterior sem desconto, com ponto decimal (ex.: `399.90`). Vazio se não exibido. |
| 9 | `valor_para` | Decimal | `.poly-price__current .andes-money-amount` | Preço atual em oferta, com ponto decimal (ex.: `189.91`). |
| 10 | `desconto` | Inteiro | `.poly-price__discount-polylabel` | Percentual de desconto sem `%` (ex.: `52` para `52% OFF`). Vazio se não exibido. |
| 11 | `condicao_preco` | Texto | `.poly-price__unit-description` | Condição associada ao `valor_para` (ex.: `no Pix`). Vazio quando preço padrão. |
| 12 | `parcelamento` | Texto | `.poly-price__installments` | Texto normalizado (em linha única) do parcelamento exibido (ex.: `6x R$ 31,65 sem juros`). Vazio se ausente. |
| 13 | `cupom` | Texto | `.poly-component__coupons` | Texto exato do cupom exibido no card. Vazio se não houver cupom. |
| 14 | `frete` | Texto | `.poly-component__shipping-v2` | Condição/prazo de envio exibido (ex.: `Frete grátis`, `Chegará grátis amanhã`). Vazio se ausente. |
| 15 | `avaliacao` | Decimal | `.poly-component__review-compacted` | Nota média de 0.0 a 5.0 com ponto decimal (ex.: `4.9`). Vazio se sem avaliação. |
| 16 | `quantidade_vendida` | Texto | `.poly-component__review-compacted` | Texto fiel exibido no card (ex.: `+100mil vendidos`, `+500 vendidos`). Vazio se ausente. |
| 17 | `quantidade_vendida_min` | Inteiro | Derivado de `quantidade_vendida` | Limite numérico inferior extraído do texto fiel (ex.: `+10mil vendidos` -> `10000`, `+500 vendidos` -> `500`). Vazio se ausente. |
| 18 | `patrocinado` | Booleano (`true`/`false`) | Presença de `.poly-component__ads-promotions` | `true` se o card for anúncio patrocinado (ad); `false` caso contrário. |
| 19 | `link_anuncio` | URL | `a.poly-component__title[href]` | URL limpa do anúncio sem fragmento `#...` nem parâmetros de tracking (ex.: `https://www.mercadolivre.com.br/.../p/MLB54014512`). |

---

## Regras de Transformação e Padronização
1. **Valores monetários (`valor_de`, `valor_para`):** remover `R$`, espaços e separador de milhar (`.`), substituindo a vírgula decimal por ponto (`.`). Ex.: `R$ 5.683` -> `5683.00` (ou `5683`); `R$ 189,91` -> `189.91`.
2. **Conversão de `quantidade_vendida_min`:**
   - `+100mil vendidos` -> `100000`
   - `+50mil vendidos` -> `50000`
   - `+10mil vendidos` -> `10000`
   - `+5mil vendidos` -> `5000`
   - `+1mil vendidos` -> `1000`
   - `+500 vendidos` -> `500`
   - Regra geral: extrair o número inteiro e multiplicar por `1000` quando seguido de `mil`; manter vazio caso o texto não contenha contagem numérica.
3. **Limpeza de `link_anuncio`:** remover tudo a partir de `#` e parâmetros de rastreamento (`tracking_id`, `deal_print_id`, `position`, `sid`, etc.), preservando o caminho canônico do produto (`/p/MLB...` ou `/MLB-...`).
4. **Normalização de texto:** remover quebras de linha internas (`\n`) e espaços duplicados em `produto`, `vendedor`, `parcelamento`, `frete` e `cupom`.

---

## Regras de Validação (v0.1.0)
- **Fidelidade estrita:** nenhum valor pode ser inventado ou estimado fora das regras explícitas acima.
- **Consistência numérica:**
  - `valor_para` obrigatório e `> 0`.
  - Quando `valor_de` existir, verificar `valor_para <= valor_de`.
  - Quando `desconto` existir, deve estar entre `1` e `99`.
  - Quando `avaliacao` existir, deve estar entre `0.0` e `5.0`.
- **Auditoria manual obrigatória:** comparar uma amostra mínima de **5 anúncios por página coletada** diretamente no navegador contra as linhas correspondentes do CSV em `data/processed/`, validando equivalência exata de título, preços, desconto, avaliação, vendas e link.
