"""ensure one assistant response per source passenger message"""
from collections.abc import Sequence
import sqlalchemy as sa
from alembic import op

revision: str = "7e2a4b9c1d33"
down_revision: str | None = "5c1e7a90d2f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

def upgrade() -> None:
    op.create_index(
        "uq_messages_assistant_reply_to",
        "messages",
        ["reply_to_id"],
        unique=True,
        postgresql_where=sa.text("sender_type = 'assistant' AND reply_to_id IS NOT NULL"),
    )

def downgrade() -> None:
    op.drop_index("uq_messages_assistant_reply_to", table_name="messages")
