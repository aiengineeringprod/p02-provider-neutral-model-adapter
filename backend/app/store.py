"""Durable invocation records in PostgreSQL.

Each row is one accepted generation. The unique (tenant, idempotency key) constraint makes replay
safe. A row that stays `in_progress` past the stale window means the executor stopped before a
terminal checkpoint, so it is reconciled to `unknown_outcome` and never reported as success.
Prompts are not stored; only their hash and length are. Output text is retained until the
retention rules in docs/security-and-runbook.md are implemented (deferred).
"""
from __future__ import annotations  # defers annotations: a class in this module defines a method named list

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, String, UniqueConstraint, func, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .contracts import DomainError, ErrorInfo, Invocation


class Base(DeclarativeBase):
    pass


class InvocationRow(Base):
    __tablename__ = "model_invocations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_invocation_idempotency"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(80), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128))
    fingerprint: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    record: Mapped[dict[str, Any]] = mapped_column(JSONB)


class Store:
    def __init__(self, url: str, stale_after_seconds: float = 150.0):
        self.engine: AsyncEngine = create_async_engine(url, pool_pre_ping=True)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.stale_after = stale_after_seconds

    async def initialize(self) -> None:
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    async def ready(self) -> None:
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def close(self) -> None:
        await self.engine.dispose()

    async def begin(self, record: Invocation, fingerprint: str) -> tuple[Invocation, bool]:
        """Insert the in-progress record, or return the existing one for this tenant and key."""
        row = InvocationRow(
            id=str(record.id),
            tenant_id=record.tenant_id,
            idempotency_key=record.idempotency_key,
            fingerprint=fingerprint,
            status=record.status,
            created_at=record.created_at,
            record=record.model_dump(mode="json"),
        )
        try:
            async with self.sessions() as session, session.begin():
                session.add(row)
            return record, True
        except IntegrityError:
            async with self.sessions() as session:
                existing = (
                    await session.execute(
                        select(InvocationRow).where(
                            InvocationRow.tenant_id == record.tenant_id,
                            InvocationRow.idempotency_key == record.idempotency_key,
                        )
                    )
                ).scalar_one()
            if existing.fingerprint != fingerprint:
                raise DomainError(
                    409, "IDEMPOTENCY_CONFLICT", "Idempotency-Key was used with a different payload"
                ) from None
            return await self._reconcile(existing), False

    async def finish(self, record: Invocation) -> None:
        async with self.sessions() as session, session.begin():
            row = await session.get(InvocationRow, str(record.id))
            if row is None:
                raise DomainError(500, "INTERNAL_FAILURE", "Invocation record disappeared")
            row.status = record.status
            row.record = record.model_dump(mode="json")

    async def get(self, invocation_id: str, tenant_id: str) -> Invocation:
        async with self.sessions() as session:
            row = await session.get(InvocationRow, invocation_id)
        if row is None or row.tenant_id != tenant_id:
            raise DomainError(
                404, "INVOCATION_NOT_FOUND", "No invocation with that ID in this tenant"
            )
        return await self._reconcile(row)

    async def list(self, tenant_id: str) -> list[Invocation]:
        async with self.sessions() as session:
            rows = (
                (
                    await session.execute(
                        select(InvocationRow)
                        .where(InvocationRow.tenant_id == tenant_id)
                        .order_by(InvocationRow.created_at.desc())
                        .limit(50)
                    )
                )
                .scalars()
                .all()
            )
        return [Invocation.model_validate(row.record) for row in rows]

    async def _reconcile(self, row: InvocationRow) -> Invocation:
        record = Invocation.model_validate(row.record)
        age = (datetime.now(UTC) - record.created_at).total_seconds()
        if record.status != "in_progress" or age <= self.stale_after:
            return record
        record.status = "unknown_outcome"
        record.completed_at = datetime.now(UTC)
        record.error = ErrorInfo(
            category="unknown_remote_outcome",
            code="EXECUTOR_INTERRUPTED",
            message="Executor stopped before a terminal checkpoint; outcome is unknown",
            retryable=False,
        )
        async with self.sessions() as session, session.begin():
            stored = await session.get(InvocationRow, row.id)
            if stored is not None and stored.status == "in_progress":
                stored.status = record.status
                stored.record = record.model_dump(mode="json")
        return record
