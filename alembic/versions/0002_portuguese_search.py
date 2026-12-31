"""Usa a configuração portuguesa no vetor de busca."""

from alembic import op

revision = "0002_portuguese_search"
down_revision = "0001_catalog"
branch_labels = None
depends_on = None


def _set_search_config(language: str) -> None:
    op.execute(f"""
        CREATE OR REPLACE FUNCTION acervo_items_search_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            NEW.search_vector :=
                setweight(to_tsvector('pg_catalog.{language}', coalesce(NEW.title, '')), 'A') ||
                setweight(to_tsvector('pg_catalog.{language}', coalesce(NEW.author, '')), 'B') ||
                setweight(to_tsvector('pg_catalog.{language}', coalesce(array_to_string(NEW.tags, ' '), '')), 'B') ||
                setweight(to_tsvector('pg_catalog.{language}', coalesce(NEW.review_cache, '')), 'C');
            RETURN NEW;
        END;
        $$;
    """)
    # O gatilho recalcula as linhas antigas e o PostgreSQL mantém o GIN atualizado.
    op.execute("UPDATE items SET title = title")


def upgrade():
    _set_search_config("portuguese")


def downgrade():
    _set_search_config("simple")
