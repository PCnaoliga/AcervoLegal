#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
: "${ACERVO_TEST_DATABASE_URL:?Defina ACERVO_TEST_DATABASE_URL com um banco dedicado terminado em _test.}"

.venv/bin/alembic check
.venv/bin/pytest
git diff --check
