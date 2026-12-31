# AcervoLegal

API local para catalogar arquivos do Google Drive, consultar o catálogo e
organizar o acervo pessoal. Nesta etapa estão disponíveis o upload, o download
em streaming e a sincronização de arquivos novos. Resenhas e controle de
leitura ficam para as próximas etapas.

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
| `POST /sync/drive` | Procura arquivos novos recursivamente nas pastas de categoria. Conta como duplicata tanto o ID conhecido quanto o SHA-256 repetido. Não apaga nem atualiza itens existentes. |

As categorias `artigo` e `referencia` mapeiam para as pastas `artigos/` e
`referencias/`. O sync informa formatos não suportados em `errors`; arquivos
nativos do Google e atalhos não são importados. Se o Drive receber um upload
mas o banco falhar em seguida, uma sincronização posterior pode catalogar o
arquivo.

## Testes

```bash
.venv/bin/pytest
```

Para incluir os testes de integração, prepare **um banco dedicado a testes**,
com nome terminado em `_test`. Os testes aplicam as migrações nele e simulam
o Google Drive, sem precisar de credenciais reais:

```bash
docker compose exec -T postgres createdb -U acervolegal acervolegal_test
ACERVO_TEST_DATABASE_URL=postgresql+asyncpg://acervolegal:acervolegal@127.0.0.1:5433/acervolegal_test .venv/bin/pytest
```
