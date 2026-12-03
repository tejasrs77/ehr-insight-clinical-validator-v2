from alembic import op

from src.platform_v2.db import Base

revision = "0001_platform"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    Base.metadata.create_all(bind)
    if bind.dialect.name == "postgresql":
        op.execute(
            "CREATE INDEX ix_ehr_chunks_fts ON ehr_chunks "
            "USING GIN (to_tsvector('simple', content))"
        )


def downgrade():
    Base.metadata.drop_all(op.get_bind())
