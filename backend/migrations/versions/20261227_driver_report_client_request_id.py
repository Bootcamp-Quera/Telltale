"""driver report client request id"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5c1e7a90d2f4"
down_revision: str | None = "d9804bb28b37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The temporary default gives each existing report its own ID.
    op.add_column(
        "driver_reports",
        sa.Column(
            "client_request_id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
    )
    op.alter_column("driver_reports", "client_request_id", server_default=None)
    op.create_unique_constraint(
        op.f("uq_driver_reports_created_by_id_client_request_id"),
        "driver_reports",
        ["created_by_id", "client_request_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("uq_driver_reports_created_by_id_client_request_id"), "driver_reports", type_="unique"
    )
    op.drop_column("driver_reports", "client_request_id")
