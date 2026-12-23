"""move llm configs off retired claude models

Revision ID: j3c4d5e6f7a8
Revises: cee8e7cf4a4d
Create Date: 2026-12-21 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "j3c4d5e6f7a8"
down_revision: Union[str, Sequence[str], None] = "cee8e7cf4a4d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

llm_configs = sa.table(
    "llm_configs",
    sa.column("provider", sa.String),
    sa.column("model", sa.String),
)

# Every Anthropic model the catalog used to offer that it no longer does, and its closest current one.
# Sonnet 4.6 keeps the sampling temperature the retired Sonnets took.
_REPLACEMENTS = {
    "claude-sonnet-4-5": "claude-sonnet-4-6",
    "claude-sonnet-4-20250514": "claude-sonnet-4-6",
    "claude-opus-4-5": "claude-opus-4-8",
}


def upgrade() -> None:
    """Point Anthropic keys saved on a retired or deprecated model at its current replacement.

    Anthropic answers a retired model with a 404, so these keys fail on every request until moved.
    """
    for old, new in _REPLACEMENTS.items():
        op.execute(
            sa.update(llm_configs)
            .where(llm_configs.c.provider == "anthropic", llm_configs.c.model == old)
            .values(model=new)
        )


def downgrade() -> None:
    """Leave the models as they are: the retired ones no longer answer, and the old value is not kept."""
