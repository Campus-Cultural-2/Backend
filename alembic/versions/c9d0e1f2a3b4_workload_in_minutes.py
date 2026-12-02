"""store certificate workload in minutes

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-02 00:00:00.000000
"""

from __future__ import annotations

from alembic import op

revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A carga horaria passa de horas inteiras para minutos (permite 1h30).
    # Os valores que ja existem sao convertidos: 4 horas viram 240 minutos.
    with op.batch_alter_table("events") as batch_op:
        batch_op.drop_constraint("ck_events_workload_hours_positive", type_="check")
        batch_op.alter_column("workload_hours", new_column_name="workload_minutes")
    op.execute("UPDATE events SET workload_minutes = workload_minutes * 60")
    with op.batch_alter_table("events") as batch_op:
        batch_op.create_check_constraint(
            "ck_events_workload_minutes_positive",
            "workload_minutes IS NULL OR workload_minutes > 0",
        )

    with op.batch_alter_table("certificates") as batch_op:
        batch_op.drop_constraint("ck_certificates_workload_hours_positive", type_="check")
        batch_op.alter_column("workload_hours", new_column_name="workload_minutes")
    op.execute("UPDATE certificates SET workload_minutes = workload_minutes * 60")
    with op.batch_alter_table("certificates") as batch_op:
        batch_op.create_check_constraint(
            "ck_certificates_workload_minutes_positive",
            "workload_minutes > 0",
        )


def downgrade() -> None:
    # Volta para horas inteiras, arredondando para cima para nunca virar zero.
    with op.batch_alter_table("certificates") as batch_op:
        batch_op.drop_constraint("ck_certificates_workload_minutes_positive", type_="check")
        batch_op.alter_column("workload_minutes", new_column_name="workload_hours")
    op.execute("UPDATE certificates SET workload_hours = (workload_hours + 59) / 60")
    with op.batch_alter_table("certificates") as batch_op:
        batch_op.create_check_constraint(
            "ck_certificates_workload_hours_positive", "workload_hours > 0"
        )

    with op.batch_alter_table("events") as batch_op:
        batch_op.drop_constraint("ck_events_workload_minutes_positive", type_="check")
        batch_op.alter_column("workload_minutes", new_column_name="workload_hours")
    op.execute("UPDATE events SET workload_hours = (workload_hours + 59) / 60")
    with op.batch_alter_table("events") as batch_op:
        batch_op.create_check_constraint(
            "ck_events_workload_hours_positive",
            "workload_hours IS NULL OR workload_hours > 0",
        )
