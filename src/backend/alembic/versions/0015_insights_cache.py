"""portfolio insights caches: daily FX rates, fund data and company country (global, no user data)

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fx_daily_rates",
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("rate_date", sa.Date(), nullable=False),
        sa.Column("rate_to_pln", sa.Numeric(20, 8), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("currency", "rate_date", name="pk_fx_daily_rates"),
    )
    op.create_table(
        "fund_data_cache",
        sa.Column("symbol", sa.String(20), primary_key=True),
        sa.Column("payload", JSONB(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "company_country_cache",
        sa.Column("symbol", sa.String(20), primary_key=True),
        sa.Column("country", sa.String(80)),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("company_country_cache")
    op.drop_table("fund_data_cache")
    op.drop_table("fx_daily_rates")
