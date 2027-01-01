# Contratos do AcervoLegal

## Frontmatter de resenhas — contrato atual

Resenhas são arquivos `.md` UTF-8 dentro de `REVIEWS_REPO_PATH`. O cabeçalho
começa na primeira linha com `---`; o leitor aceita `---` ou `...` como
fechamento e espera um mapa YAML com chaves de texto. O corpo após o
delimitador é Markdown livre e fica indexado no catálogo como `review_cache`.

| Campo | Tipo e uso |
| --- | --- |
| `acervo_id` | UUID do item. Identificador usado pelo sync; não altere nem reutilize em outra nota. |
| `title`, `author`, `category` | Metadados descritivos do catálogo. `author` pode ser `null`. A edição externa desses campos não sobrescreve o catálogo pelo sync. |
| `status` | `quero_ler`, `lendo`, `lido` ou `abandonado`. |
| `progress_page` | Inteiro de 0 a 2.147.483.647; não pode exceder `total_pages` quando esse dado existe no catálogo. |
| `progress_percent` | Número de 0 a 100, com até duas casas decimais. Quando omitido e a página é informada com total conhecido, o sync calcula o percentual. |
| `rating` | Número de 0 a 10, com até uma casa decimal. `null` limpa a nota. |
| `tags` | Lista de textos não vazios, com até 100 caracteres por tag. |
| `gdrive_file_id` | ID do arquivo vinculado no Drive ou `null`. Informativo; o sync não altera o armazenamento a partir do YAML. |
| `updated_at` | Timestamp ISO 8601 escrito pela API; informativo no sync. |

### Modelos por categoria

Os modelos UTF-8 são versionados em [`app/templates_md/`](../app/templates_md/).
`POST /items/{id}/init-review` preenche os campos comuns com os dados do item
e grava `<slug>-<uuid>.md` na subpasta da categoria. Notas existentes são
reutilizadas, sem troca de modelo.

| Modelo | Categorias | Campos extras e corpo |
| --- | --- | --- |
| [`Template-Resenha.md`](../app/templates_md/Template-Resenha.md) | `ficcao`, `nao_ficcao`, `diversao` | `quant_capitulos` começa nulo; `link_livro`, `data_inicio` e `data_final` começam como texto vazio. O corpo traz as seções de avaliação, da sinopse ao veredito. |
| [`Template-tecnico.md`](../app/templates_md/Template-tecnico.md) | `tecnico`, `artigo`, `referencia` | `obsidian_note` começa como texto vazio. O corpo inclui o título do item, o WikiLink `[[nome-da-nota-ou-moc]]` para substituir manualmente e espaço para um resumo indexado. |

Os campos extras são locais ao Markdown: não têm validação nem colunas
próprias no catálogo. O WikiLink é um ponto de partida, não uma integração
com o CofreObsidian nem um espelho automático de `obsidian_note`.

### Edição e sincronização

- `PUT /items/{id}/review` atualiza somente o corpo, preservando o cabeçalho
  existente. `PATCH /items/{id}` reflete no YAML os campos alterados e
  `updated_at`, preservando o corpo e os valores das propriedades não alteradas.
- `POST /sync/reviews` importa `status`, `progress_page`, `progress_percent`,
  `rating`, `tags`, corpo e caminho relativo. Campos de leitura ausentes não
  sobrescrevem valores, salvo o cálculo do percentual descrito acima. Nota
  sem `acervo_id` ou com ID de item inexistente é ignorada. ID inválido,
  duplicado, YAML malformado ou UTF-8 inválido são relatados em `errors`.
  O sync não reescreve os campos extras do YAML. As pastas `_templates` e
  `templates_md`, arquivos e diretórios ocultos, links simbólicos e nomes
  inválidos não entram na varredura.
- Citações registradas pela API ficam no PostgreSQL. A seção de citações
  no Markdown é texto livre; não existe espelhamento automático.

## LinkFlow — proposta para futura revisão (não implementada)

**Objetivo:** promover um link selecionado no LinkFlow ao catálogo sem baixar
o conteúdo nem criar um arquivo no Google Drive. O contrato sugerido é
`POST /items/from-linkflow` com corpo JSON:

| Campo proposto | Uso |
| --- | --- |
| `source_link_id` | UUID estável do link no LinkFlow, obrigatório. A versão mínima pressupõe uma única instância de origem. |
| `url` | URL HTTP(S) de origem, obrigatória. Apenas armazenar, sem acessar a URL durante a promoção. O local de persistência desse campo ainda precisa ser decidido. |
| `title`, `category` | Título e categoria do catálogo; obrigatórios. |
| `author`, `tags` | Metadados opcionais; seguem as regras do cadastro manual. |

**Deduplicação proposta:** `source_link_id` é a chave da promoção. Uma
restrição única para valores não nulos deve impedir duplicatas mesmo com
requisições concorrentes; a rota retorna `201` na primeira promoção e `200`
com o item existente nas repetições, sem sobrescrever edições locais. URLs
iguais com IDs diferentes não são mescladas automaticamente. Campos
inválidos retornariam `422`.

O item sugerido nasce com `format: web` e sem vínculo de arquivo. A migração
para a URL e a restrição de unicidade, a identificação de múltiplas
origens e a autorização entre serviços dependem de aprovação. A proposta
não cria rota, integração ou mudança no OpenAPI atual.
