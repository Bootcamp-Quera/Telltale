"""which driver report a history event is about"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b3f8d21c6a40"
down_revision: str | None = "7e2a4b9c1d33"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("history_events", sa.Column("report_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_history_events_report_id_driver_reports"),
        "history_events",
        "driver_reports",
        ["report_id"],
        ["id"],
    )
    op.create_check_constraint(
        op.f("ck_history_events_report_update_has_report"),
        "history_events",
        "event_type <> 'report_updated' OR report_id IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_history_events_report_update_has_report"), "history_events", type_="check"
    )
    op.drop_constraint(
        op.f("fk_history_events_report_id_driver_reports"), "history_events", type_="foreignkey"
    )
    op.drop_column("history_events", "report_id")
