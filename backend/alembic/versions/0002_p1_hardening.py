"""P1 hardening: token_version, composite unique constraints, RESTRICT FKs

Revision ID: 0002_p1_hardening
Revises: 11a9e4238a45
Create Date: 2026-12-23
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_p1_hardening"
down_revision: Union[str, None] = "11a9e4238a45"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _sqlite_replace_fk_ondelete(table_name: str, col_name: str, ref_table: str, fk_name: str, ondelete: str) -> None:
    """Safely replace an unnamed or named single-column FK on SQLite without leaving duplicate FKs."""
    bind = op.get_bind()
    meta = sa.MetaData()
    tbl = sa.Table(table_name, meta, autoload_with=bind)
    # Remove any existing FK constraint targeting col_name
    for c in list(tbl.constraints):
        if isinstance(c, sa.ForeignKeyConstraint):
            cols = [el.parent.name for el in c.elements]
            if cols == [col_name]:
                tbl.constraints.discard(c)
    # Remove column-level ForeignKey markers referencing col_name
    tbl.c[col_name].foreign_keys.clear()
    with op.batch_alter_table(table_name, copy_from=tbl, recreate="always") as batch_op:
        batch_op.create_foreign_key(fk_name, ref_table, [col_name], ["id"], ondelete=ondelete)


def upgrade() -> None:
    # 1. Add token_version column for JWT invalidation on password change
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("token_version", sa.Integer(), server_default="0", nullable=False)
        )

    # 2. Composite unique constraints (workspace-scoped)
    with op.batch_alter_table("integrations", schema=None) as batch_op:
        batch_op.create_unique_constraint(
            "uq_integrations_workspace_type", ["workspace_id", "type"]
        )

    with op.batch_alter_table("staff", schema=None) as batch_op:
        batch_op.create_unique_constraint(
            "uq_staff_workspace_email", ["workspace_id", "email"]
        )

    op.create_index(
        "uq_contacts_workspace_email_nonempty",
        "contacts",
        ["workspace_id", "email"],
        unique=True,
        sqlite_where=sa.text("email IS NOT NULL AND email != ''"),
        postgresql_where=sa.text("email IS NOT NULL AND email != ''"),
    )

    # 3. Protect historical records: change service_id and form_id FKs from CASCADE -> RESTRICT
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _sqlite_replace_fk_ondelete("bookings", "service_id", "services", "fk_bookings_service_id_restrict", "RESTRICT")
        _sqlite_replace_fk_ondelete("form_submissions", "form_id", "forms", "fk_form_submissions_form_id_restrict", "RESTRICT")
    else:
        if op.get_context().as_sql:
            # Offline (--sql) mode cannot inspect a live DB; emit standard PG default constraint names.
            op.execute("ALTER TABLE bookings DROP CONSTRAINT IF EXISTS bookings_service_id_fkey")
            op.create_foreign_key(
                "fk_bookings_service_id_restrict", "bookings", "services", ["service_id"], ["id"], ondelete="RESTRICT"
            )
            op.execute("ALTER TABLE form_submissions DROP CONSTRAINT IF EXISTS form_submissions_form_id_fkey")
            op.create_foreign_key(
                "fk_form_submissions_form_id_restrict", "form_submissions", "forms", ["form_id"], ["id"], ondelete="RESTRICT"
            )
        else:
            insp = sa.inspect(bind)
            for fk in insp.get_foreign_keys("bookings"):
                if fk.get("constrained_columns") == ["service_id"] and fk.get("name"):
                    op.drop_constraint(fk["name"], "bookings", type_="foreignkey")
            op.create_foreign_key(
                "fk_bookings_service_id_restrict", "bookings", "services", ["service_id"], ["id"], ondelete="RESTRICT"
            )
            for fk in insp.get_foreign_keys("form_submissions"):
                if fk.get("constrained_columns") == ["form_id"] and fk.get("name"):
                    op.drop_constraint(fk["name"], "form_submissions", type_="foreignkey")
            op.create_foreign_key(
                "fk_form_submissions_form_id_restrict", "form_submissions", "forms", ["form_id"], ["id"], ondelete="RESTRICT"
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _sqlite_replace_fk_ondelete("form_submissions", "form_id", "forms", "fk_form_submissions_form_id_cascade", "CASCADE")
        _sqlite_replace_fk_ondelete("bookings", "service_id", "services", "fk_bookings_service_id_cascade", "CASCADE")
    else:
        op.drop_constraint("fk_form_submissions_form_id_restrict", "form_submissions", type_="foreignkey")
        op.create_foreign_key(
            "fk_form_submissions_form_id_cascade", "form_submissions", "forms", ["form_id"], ["id"], ondelete="CASCADE"
        )
        op.drop_constraint("fk_bookings_service_id_restrict", "bookings", type_="foreignkey")
        op.create_foreign_key(
            "fk_bookings_service_id_cascade", "bookings", "services", ["service_id"], ["id"], ondelete="CASCADE"
        )

    op.drop_index("uq_contacts_workspace_email_nonempty", table_name="contacts")

    with op.batch_alter_table("staff", schema=None) as batch_op:
        batch_op.drop_constraint("uq_staff_workspace_email", type_="unique")

    with op.batch_alter_table("integrations", schema=None) as batch_op:
        batch_op.drop_constraint("uq_integrations_workspace_type", type_="unique")

    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("token_version")
