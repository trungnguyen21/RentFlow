from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Integer,
    Numeric,
    String,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


class RentRequestRow(Base):
    __tablename__ = "rent_requests"

    id = Column(String, primary_key=True)
    landlord_id = Column(String, nullable=False, index=True)
    renter_id = Column(String, nullable=False, index=True)
    amount = Column(Numeric(12, 2), nullable=False)
    due_day = Column(Integer, nullable=False, default=1)
    status = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False)


class RequestInstanceRow(Base):
    __tablename__ = "request_instances"

    id = Column(String, primary_key=True)
    request_id = Column(String, nullable=False, index=True)
    cycle_period = Column(String, nullable=False)
    idempotency_key = Column(String, nullable=False, unique=True, index=True)
    amount_snapshot = Column(Numeric(12, 2), nullable=False)
    state = Column(String, nullable=False)
    retry_count_charge = Column(Integer, nullable=False, default=0)
    retry_count_disbursement = Column(Integer, nullable=False, default=0)
    failure_reason = Column(String, nullable=True)
    needs_review = Column(Boolean, nullable=False, default=False)
    review_note = Column(String, nullable=True)
    torn = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False)


class LedgerEntryRow(Base):
    __tablename__ = "ledger_entries"

    id = Column(String, primary_key=True)
    instance_id = Column(String, nullable=False, index=True)
    account = Column(String, nullable=False)
    debit = Column(Numeric(12, 2), nullable=True)
    credit = Column(Numeric(12, 2), nullable=True)
    note = Column(String, nullable=False)
    resulting_state = Column(String, nullable=False)
    timestamp = Column(DateTime(timezone=True), nullable=False, index=True)


class BankStatementMockRow(Base):
    __tablename__ = "bank_statement_mock"

    id = Column(String, primary_key=True)
    instance_id = Column(String, nullable=True, index=True)
    amount = Column(Numeric(12, 2), nullable=False)
    external_ref = Column(String, nullable=False)
    timestamp = Column(DateTime(timezone=True), nullable=False)


def make_engine(db_path: str):
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False, "timeout": 15}
    )

    @event.listens_for(engine, "connect")
    def _enable_wal(dbapi_connection, _):
        # Default rollback-journal mode makes a writer's commit block on
        # concurrent readers, which the ops dashboard's 1s poll produces
        # continuously — that's what causes intermittent "database is
        # locked" 500s on POST /ops/advance-cycle. WAL lets readers and the
        # writer proceed without blocking each other.
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

    return engine


def make_session_factory(engine):
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)
