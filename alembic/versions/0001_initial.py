"""initial schema: stores, store_devices, ping_statuses, balance_snapshots, alerts, users, audit_log

Единая схема после поглощения legacy-сайта network_inventory. Ревизия переписана,
а не дополнена: прода нет, в git один коммит — цепочка миграций, отменяющих саму
себя, была бы фальшивой археологией. Локальные БД пересоздаются заново.

Revision ID: 0001
Revises:
Create Date: 2026-07-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("full_name", sa.String(128), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        # bcrypt для новых, legacy Werkzeug scrypt:32768:8:1$... до первого входа.
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(16), nullable=False, server_default="line1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_users_username", "users", ["username"], unique=True)

    op.create_table(
        "stores",
        sa.Column("id", sa.Integer(), primary_key=True),
        # Код магазина канонично в верхнем регистре: legacy-источники писали его
        # по-разному (Dz1 в БД против DZ1 в листе «кассы»).
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("region", sa.String(64), nullable=False),
        sa.Column("gateway_ip", sa.String(45), nullable=True),
        sa.Column("mikrotik_dns", sa.String(128), nullable=True),
        sa.Column("anydesk_id", sa.String(64), nullable=True),
        sa.Column("login_mikrotik", sa.String(64), nullable=True),
        sa.Column("password_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("isp", sa.String(64), nullable=True),
        sa.Column("login_internet", sa.String(64), nullable=True),
        sa.Column("sim_number", sa.String(64), nullable=True),
        sa.Column("lte_interface", sa.String(32), nullable=True, server_default="lte1"),
        sa.Column("sim_operator", sa.String(64), nullable=True),
        sa.Column("sim_imsi", sa.String(32), nullable=True),
        sa.Column("balance_provider", sa.String(32), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=True),
    )
    op.create_index("ix_stores_code", "stores", ["code"], unique=True)
    op.create_index("ix_stores_region", "stores", ["region"])
    op.create_index("ix_stores_isp", "stores", ["isp"])

    op.create_table(
        "store_devices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("dns_name", sa.String(128), nullable=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("is_ping_target", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("needs_ip_review", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("store_id", "kind", name="uq_store_device_kind"),
    )
    op.create_index("ix_store_devices_store_id", "store_devices", ["store_id"])

    op.create_table(
        "ping_statuses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "device_id", sa.Integer(), sa.ForeignKey("store_devices.id"), nullable=False
        ),
        sa.Column("online", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_online_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_ping_statuses_device_id", "ping_statuses", ["device_id"], unique=True)

    op.create_table(
        "balance_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("balance", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(8), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="unknown"),
        sa.Column("source", sa.String(16), nullable=False, server_default="ussd"),
        sa.Column("raw", sa.JSON(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_balance_snapshots_store_id", "balance_snapshots", ["store_id"])
    op.create_index("ix_balance_snapshots_checked_at", "balance_snapshots", ["checked_at"])

    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False, server_default="balance"),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index("ix_alerts_store_id", "alerts", ["store_id"])

    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        # Денормализовано намеренно: запись должна пережить удаление пользователя.
        sa.Column("actor_username", sa.String(64), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("object_type", sa.String(32), nullable=True),
        sa.Column("object_id", sa.Integer(), nullable=True),
        sa.Column("object_label", sa.String(128), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("ip", sa.String(45), nullable=True),
    )
    op.create_index("ix_audit_log_at", "audit_log", ["at"])
    op.create_index("ix_audit_log_action", "audit_log", ["action"])


def downgrade() -> None:
    op.drop_table("audit_log")
    op.drop_table("alerts")
    op.drop_table("balance_snapshots")
    op.drop_table("ping_statuses")
    op.drop_table("store_devices")
    op.drop_table("stores")
    op.drop_table("users")
