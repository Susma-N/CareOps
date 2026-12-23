"""P2+P3: bookings.reminder_sent_at, outbox_events, staff_invitations, message unread index

Revision ID: 0003_p2_p3
Revises: 0002_p1_hardening
Create Date: 2026-12-23
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.models.models


revision: str = "0003_p2_p3"
down_revision: Union[str, None] = "0002_p1_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("bookings", schema=None) as batch_op:
        batch_op.add_column(sa.Column("reminder_sent_at", sa.DateTime(), nullable=True))
        batch_op.create_index("ix_bookings_reminder_sent_at", ["reminder_sent_at"], unique=False)

    op.create_index(
        "ix_messages_workspace_unread",
        "messages",
        ["workspace_id", "direction", "is_read"],
        unique=False,
    )

    op.create_table(
        "outbox_events",
        sa.Column("id", app.models.models.GUID(), nullable=False),
        sa.Column("workspace_id", app.models.models.GUID(), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("next_retry_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("processed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_outbox_events_workspace_id", "outbox_events", ["workspace_id"])
    op.create_index("ix_outbox_events_event_type", "outbox_events", ["event_type"])
    op.create_index("ix_outbox_events_idempotency_key", "outbox_events", ["idempotency_key"], unique=True)
    op.create_index("ix_outbox_events_status", "outbox_events", ["status"])
    op.create_index("ix_outbox_events_next_retry_at", "outbox_events", ["next_retry_at"])
    op.create_index("ix_outbox_events_created_at", "outbox_events", ["created_at"])
    op.create_index("ix_outbox_status_retry", "outbox_events", ["status", "next_retry_at"])

    op.create_table(
        "staff_invitations",
        sa.Column("id", app.models.models.GUID(), nullable=False),
        sa.Column("workspace_id", app.models.models.GUID(), nullable=False),
        sa.Column("staff_id", app.models.models.GUID(), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=100), nullable=True),
        sa.Column("role", sa.String(length=30), nullable=False),
        sa.Column("permissions", sa.JSON(), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(), nullable=True),
        sa.Column("created_by_id", app.models.models.GUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["staff_id"], ["staff.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_staff_invitations_workspace_id", "staff_invitations", ["workspace_id"])
    op.create_index("ix_staff_invitations_email", "staff_invitations", ["email"])
    op.create_index("ix_staff_invitations_token_hash", "staff_invitations", ["token_hash"], unique=True)


def downgrade() -> None:
    op.drop_table("staff_invitations")
    op.drop_table("outbox_events")
    op.drop_index("ix_messages_workspace_unread", table_name="messages")
    with op.batch_alter_table("bookings", schema=None) as batch_op:
        batch_op.drop_index("ix_bookings_reminder_sent_at")
        batch_op.drop_column("reminder_sent_at")
