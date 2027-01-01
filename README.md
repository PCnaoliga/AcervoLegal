# AcervoLegal

API local para catalogar arquivos do Google Drive, consultar o catálogo e
organizar o acervo pessoal. Além de upload, download em streaming e
sincronização de arquivos, a API mantém resenhas em Markdown editáveis no
Obsidian ou no Neovim.

## Ambiente local

É necessário Python 3.12+ e Docker Compose. Rode os comandos da raiz do projeto:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
cp -n .env.example .env
docker compose up -d --wait postgres
.venv/bin/alembic upgrade head
```

O PostgreSQL do projeto usa `127.0.0.1:5433`. Se usar outro banco, ajuste
`DATABASE_URL` no `.env`.

No NixOS, se o `greenlet` não encontrar `libstdc++.so.6`, entre com
`nix-shell` na raiz do projeto antes de rodar Python, Alembic ou pytest. O
`shell.nix` adiciona a biblioteca ao ambiente do projeto sem alterar o sistema.

## Autorizar o Google Drive

1. No Google Cloud, ative a Google Drive API e configure a tela de consentimento
   OAuth. Se o app estiver em modo de teste, adicione sua conta como usuária de
   teste. Para apps externos nesse modo, o refresh token do Drive pode expirar
   após sete dias; nesse caso, autorize novamente.
2. Baixe o JSON de um cliente OAuth do tipo **Aplicativo para computador** para
   `credentials/client_secret.json`.
3. No `.env`, informe `GDRIVE_ROOT_FOLDER_ID` com o trecho depois de `/folders/`
   no link da pasta `AcervoLegal`. Se ficar vazio, a API procura, por nome, uma
   única pasta correspondente no nível raiz de Meu Drive.
4. Execute `.venv/bin/python scripts/auth_gdrive.py` e autorize no navegador
   com a conta que consegue abrir a pasta. Use `--no-browser` para exibir
   o link no terminal e abri-lo manualmente na mesma máquina.

O script solicita o escopo completo do Drive para alcançar também arquivos
adicionados fora do app. Depois de verificar acesso à raiz, salva
`credentials/token.json` e relata quais das seis subpastas encontrou. O driver
pode criar as que estiverem faltando no primeiro uso. `.env` e `credentials/`
não devem ser versionados.

## Usar a API

```bash
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

No NixOS, também é possível iniciar direto no ambiente Nix:

```bash
nix-shell --run '.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000'
```

Abra [Swagger (`/docs`)](http://127.0.0.1:8000/docs). A API não tem autenticação
própria ainda; mantenha-a acessível apenas localmente.

## Interface web local (v2.3)

No mesmo servidor, abra [o catálogo (`/ui`)](http://127.0.0.1:8000/ui).
A interface usa Jinja2 e HTMX servido localmente (2.0.11, licença 0BSD). Não
precisa de Node, CDN nem etapa de build.

- Busque em título, autor, tags ou resenha e combine a busca com categoria,
  status, tag e nota mínima. Busca, filtros e página ficam na URL.
- Abra um item para ver a resenha com HTML sanitizado, as citações e o
  progresso. O link de download só aparece para itens com arquivo no Drive.
- Salve status, página, percentual ou nota no detalhe. O formulário usa o
  mesmo `PATCH /items/{id}` da API; deixe o percentual manual em branco para
  permitir o cálculo automático pela página, quando houver total conhecido.
- Abra [Novo item (`/ui/items/new`)](http://127.0.0.1:8000/ui/items/new) para
  cadastrar um item sem arquivo ou usar o formulário separado de upload para
  o Drive. Após salvar, a interface abre o detalhe do item. Uma duplicata no
  upload não cria outro item e mantém os campos preenchidos.
- No detalhe, use **Iniciar resenha (.md)** para criar o arquivo quando
  ainda não houver resenha vinculada. Edite-o no Obsidian ou Neovim. O
  formulário **Adicionar citação** grava no catálogo e atualiza a lista
  sem recarregar a página.
- No [painel de sincronização (`/ui/sync`)](http://127.0.0.1:8000/ui/sync),
  execute o sync do Drive ou do Markdown separadamente e acompanhe o resumo.
  O sync do Drive percorre as pastas de todas as categorias.

Anexar arquivos a itens existentes e editar Markdown pela web continuam
fora do escopo.
Não exponha a interface ou a API fora de `127.0.0.1`: ambas são locais e
não têm autenticação própria.

## Endpoints da API

| Endpoint | Uso |
| --- | --- |
| `GET /health` | Verifica o PostgreSQL (`SELECT 1`), a pasta de resenhas e o acesso OAuth à raiz do Google Drive. Retorna `200` se todos estiverem disponíveis e `503` se algum falhar, sem expor credenciais. |
| `POST /items` | Cadastra um item sem arquivo no Drive. `title` e `category` são obrigatórios; `format`, `author`, `total_pages` e os metadados de leitura são opcionais. |
| `GET /items` | Lista com `page` (padrão 1) e `page_size` (padrão 20, máximo 100). Combina os filtros `category`, `status`, `tag` e `min_rating` com a busca `q`. |
| `GET /items/{item_id}` | Retorna os metadados completos, as citações e o caminho e corpo indexado da resenha. |
| `PATCH /items/{item_id}` | Atualiza título, autor, status, progresso, nota e tags. Se houver uma resenha, reflete os campos alterados no YAML sem substituir o corpo. |
| `POST /items/{item_id}/quotes` | Registra uma citação no catálogo. `content` é obrigatório; `page` e `note` são opcionais. |
| `POST /items/upload` | Envia `file`, `title`, `category` e, opcionalmente, `author` e `tags` via `multipart/form-data`. Repita `tags` para enviar vários valores. Retorna `409` para conteúdo já catalogado. |
| `GET /items/{item_id}/file` | Baixa o arquivo do item pelo UUID devolvido pelo upload, em streaming. |
| `POST /items/{item_id}/init-review` | Cria a resenha na pasta da categoria, se ainda não existir. Retorna o caminho relativo e o Markdown completo. |
| `PUT /items/{item_id}/review` | Substitui somente o corpo da resenha. Envie `text/markdown` ou JSON `{"content":"..."}` sem o frontmatter. |
| `POST /sync/drive` | Procura arquivos novos recursivamente nas pastas de categoria. Conta como duplicata tanto o ID conhecido quanto o SHA-256 repetido. Não apaga nem atualiza itens existentes. |
| `POST /sync/reviews` | Lê arquivos Markdown locais e sincroniza o corpo e os metadados de leitura usando o `acervo_id`. Retorna `checked`, `updated`, `skipped` e `errors`. |

As categorias `artigo` e `referencia` mapeiam para as pastas `artigos/` e
`referencias/`. O sync informa formatos não suportados em `errors`; arquivos
nativos do Google e atalhos não são importados. Se o Drive receber um upload
mas o banco falhar em seguida, uma sincronização posterior pode catalogar o
arquivo.

A busca usa stemming em português e ordena por relevância. Título, autor,
tags e corpo da resenha entram no índice; o resultado da listagem não
inclui o corpo completo. Exemplo:
`GET /items?q=engenharia&category=tecnico&status=lendo&min_rating=8&page=1`.
Ao enviar `progress_page` com um total de páginas conhecido, o percentual é
recalculado se `progress_percent` não for enviado. A escala de `rating` é
de 0 a 10; use `null` para limpar a nota. Na v1, citações criadas pela API
ficam no PostgreSQL. A API não as replica no Markdown nem tenta importar
citações de seções livres da resenha.

## Resenhas locais

Veja [Contratos](docs/CONTRATOS.md) para os campos do frontmatter e o
rascunho da integração com o LinkFlow, que ainda não foi implementada.

Ao iniciar uma resenha, o AcervoLegal escolhe um modelo UTF-8 de
[`app/templates_md/`](app/templates_md/):

- `Template-Resenha.md` para `ficcao`, `nao_ficcao` e `diversao`, com seções
  de avaliação e campos para capítulos, link e datas.
- `Template-tecnico.md` para `tecnico`, `artigo` e `referencia`, com campo
  e WikiLink para uma nota do Obsidian e espaço para um resumo pesquisável.

Os modelos valem apenas para novas resenhas; a troca de modelos não
reescreve notas existentes. O sync ignora pastas chamadas `_templates` ou
`templates_md`, e os campos extras permanecem no YAML.

Os caminhos das resenhas são relativos a `REVIEWS_REPO_PATH` (`./resenhas` por
padrão). Você pode editar o corpo e o frontmatter diretamente e executar
`POST /sync/reviews` para atualizar o índice. Se mover uma nota dentro dessa
pasta, mantenha o `acervo_id` e sincronize para atualizar o caminho no
catálogo. Notas sem `acervo_id` são ignoradas; UUIDs repetidos e frontmatter
inválido são informados em `errors`. Pastas ocultas, como `.obsidian/`, e
links simbólicos não são importados.

Com `REVIEWS_AUTO_COMMIT=false` (padrão), a API não faz commits. Se ativar a
opção em uma pasta versionada, alterações feitas pela API são commitadas
localmente, sem incluir arquivos não relacionados que estejam no stage e
sem enviar ao remoto. `POST /sync/reviews` apenas importa os arquivos;
ele não os reescreve nem cria commits.

## Testes

```bash
.venv/bin/pytest
```

Para incluir os testes de integração, prepare **um banco dedicado a testes**,
com nome terminado em `_test`. Os testes aplicam as migrações nele, usam um
diretório temporário para as resenhas e simulam o Google Drive, sem precisar
de credenciais reais:

```bash
docker compose exec -T postgres createdb -U acervolegal acervolegal_test
ACERVO_TEST_DATABASE_URL=postgresql+asyncpg://acervolegal:acervolegal@127.0.0.1:5433/acervolegal_test .venv/bin/pytest
```

Com a base local atualizada e o banco de testes disponível, rode todas as
verificações juntas:

```bash
ACERVO_TEST_DATABASE_URL=postgresql+asyncpg://acervolegal:acervolegal@127.0.0.1:5433/acervolegal_test ./scripts/check.sh
```

No NixOS, execute esse comando dentro do `nix-shell`. O script verifica o
esquema local via Alembic, executa pytest no banco de testes e valida o diff
do Git. A suíte não usa o Google Drive real.
