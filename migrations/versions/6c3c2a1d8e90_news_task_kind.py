"""Allow the additive NEWS task kind without changing old task records."""

from alembic import op

revision = "6c3c2a1d8e90"
down_revision = "313615b784fa"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("task_kind", "tasks", type_="check")
    op.create_check_constraint("task_kind", "tasks", "kind IN ('ask','summarize','news')")


def downgrade():
    # PostgreSQL rejects this downgrade while NEWS rows exist; never delete them.
    op.drop_constraint("task_kind", "tasks", type_="check")
    op.create_check_constraint("task_kind", "tasks", "kind IN ('ask','summarize')")
