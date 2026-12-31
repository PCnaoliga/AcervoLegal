"""Cria o catálogo e o índice de busca."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_catalog"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "items",
        sa.Column("id", postgresql.UUID(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("author", sa.Text()),
        sa.Column("category", sa.Enum(
            "tecnico", "ficcao", "nao_ficcao", "artigo", "referencia", "diversao",
            name="item_category",
        ), nullable=False),
        sa.Column("format", sa.String(20)),
        sa.Column("total_pages", sa.Integer()),
        sa.Column("storage_driver", sa.String(30)),
        sa.Column("storage_ref", sa.Text()),
        sa.Column("drive_path", sa.Text()),
        sa.Column("mime_type", sa.String(100)),
        sa.Column("file_size_bytes", sa.BigInteger()),
        sa.Column("sha256", sa.CHAR(64)),
        sa.Column("tags", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("status", sa.Enum(
            "quero_ler", "lendo", "lido", "abandonado", name="item_status",
        ), nullable=False, server_default="quero_ler"),
        sa.Column("progress_page", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("progress_percent", sa.Numeric(5, 2), nullable=False, server_default=sa.text("0")),
        sa.Column("rating", sa.Numeric(3, 1)),
        sa.Column("review_md_path", sa.Text()),
        sa.Column("review_cache", sa.Text()),
        sa.Column("search_vector", postgresql.TSVECTOR(), nullable=False),
        sa.Column("source_link_id", postgresql.UUID()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("sha256", name="uq_items_sha256"),
        sa.UniqueConstraint("storage_driver", "storage_ref", name="uq_items_storage_ref"),
        sa.CheckConstraint("progress_percent BETWEEN 0 AND 100", name="ck_items_progress_percent"),
        sa.CheckConstraint("progress_page >= 0", name="ck_items_progress_page"),
        sa.CheckConstraint("total_pages > 0", name="ck_items_total_pages"),
        sa.CheckConstraint("file_size_bytes >= 0", name="ck_items_file_size"),
        sa.CheckConstraint("rating BETWEEN 0 AND 10", name="ck_items_rating"),
    )
    op.execute("""
        CREATE FUNCTION acervo_items_search_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            NEW.search_vector :=
                setweight(to_tsvector('pg_catalog.simple', coalesce(NEW.title, '')), 'A') ||
                setweight(to_tsvector('pg_catalog.simple', coalesce(NEW.author, '')), 'B') ||
                setweight(to_tsvector('pg_catalog.simple', coalesce(array_to_string(NEW.tags, ' '), '')), 'B') ||
                setweight(to_tsvector('pg_catalog.simple', coalesce(NEW.review_cache, '')), 'C');
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER items_search_update
        BEFORE INSERT OR UPDATE OF title, author, tags, review_cache ON items
        FOR EACH ROW EXECUTE FUNCTION acervo_items_search_update();
    """)
    op.create_index("ix_items_search_vector", "items", ["search_vector"], postgresql_using="gin")
    op.create_table(
        "quotes",
        sa.Column("id", postgresql.UUID(), primary_key=True),
        sa.Column("item_id", postgresql.UUID(), sa.ForeignKey("items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("page", sa.Integer()),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_quotes_item_id", "quotes", ["item_id"])


def downgrade():
    op.drop_table("quotes")
    op.drop_table("items")
    op.execute("DROP FUNCTION acervo_items_search_update()")
    sa.Enum(name="item_status").drop(op.get_bind())
    sa.Enum(name="item_category").drop(op.get_bind())
