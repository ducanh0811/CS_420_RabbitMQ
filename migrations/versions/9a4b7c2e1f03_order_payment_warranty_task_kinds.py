"""Allow additive ORDER, PAYMENT, and WARRANTY task kinds without changing old rows."""

from alembic import op

revision = "9a4b7c2e1f03"
down_revision = "6c3c2a1d8e90"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("task_kind", "tasks", type_="check")
    op.create_check_constraint(
        "task_kind",
        "tasks",
        "kind IN ('ask','summarize','news','order','payment','warranty')",
    )


def downgrade():
    # PostgreSQL rejects this downgrade while commerce rows exist; never delete them.
    op.drop_constraint("task_kind", "tasks", type_="check")
    op.create_check_constraint("task_kind", "tasks", "kind IN ('ask','summarize','news')")
