# Estrutura dos Arquivos de Dados

- **Diretório de origem:** `data/raw/` (`.xlsx`, `.xls`, `.csv`)
- **Diretório de saída:** `data/processed/` (`.xlsx`, `.csv`)
- **Frequência de atualização:** (ex.: estático / atualizado mensalmente)

## Arquivos e Abas Disponíveis

### Arquivo / Aba 1: `nome_do_arquivo.csv` (ou aba `Vendas` do `.xlsx`)
- **Separador / Encoding (se CSV):** (ex.: `;` ou `,` | `UTF-8`)

| Coluna | Tipo | Descrição / Exemplo |
| :--- | :--- | :--- |
| `data_extracao` | Data (`YYYY-MM-DD`) | Data da operação (ex.: `2026-11-15`) |
| `produto` | Texto | Nome do item |
| `valor_de` | Decimal | Valor sem desconto |
| `valor_para` | Decimal | Valor com desconto |
| `desconto` | Decimal | Valor percentual do desconto |
| `avaliacao` | Decimal | Valor decimal de avaliação (estrela) |
| `quantidade_vendida` | Inteiro | Valor do número de vendas, caso não haja deixe como NULLL |
| `cupom` | Texto | Cupom para atribuir o desconto, caso não haja deixe como NULL|
| `link_anuncio` | Hyperlink | Link do anúncio |
