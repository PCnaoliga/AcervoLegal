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

Abra [Swagger (`/docs`)](http://127.0.0.1:8000/docs). A API não tem autenticação
própria ainda; mantenha-a acessível apenas localmente.

| Endpoint | Uso |
| --- | --- |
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

## Resenhas locais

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
