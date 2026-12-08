from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from app.database.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Vehicle(Base):
    __tablename__ = "vehicles"

    id = Column(Integer, primary_key=True, index=True)
    make = Column(String(64), nullable=False)
    model = Column(String(64), nullable=False)
    variant = Column(String(64), nullable=False)
    vehicle_type = Column(String(32), nullable=False, index=True)  # SUV, Sedan, Hatchback, MPV
    transmission = Column(String(32), nullable=False, index=True)  # automatic, manual
    fuel_type = Column(String(32), nullable=False, index=True)  # petrol, diesel, ev, cng
    condition = Column(String(16), nullable=False, index=True)  # new, pre-owned
    price = Column(Float, nullable=False, index=True)  # INR
    year = Column(Integer, nullable=False, default=2026)
    mileage_kmpl = Column(Float, nullable=True)
    in_stock = Column(Boolean, default=True, nullable=False)
    dealership_id = Column(Integer, default=101, nullable=False)


class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(String(64), primary_key=True, index=True)
    customer_id = Column(String(64), nullable=False, index=True)
    status = Column(String(32), default="ai_active", nullable=False)  # ai_active, human_handover, resolved
    escalation_reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    messages = relationship("Message", back_populates="conversation", order_by="Message.created_at")
    lead = relationship("Lead", back_populates="conversation", uselist=False)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "idempotency_key", name="uq_conv_idempotency"),
    )

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(String(64), ForeignKey("conversations.id"), nullable=False, index=True)
    idempotency_key = Column(String(128), nullable=True, index=True)
    role = Column(String(32), nullable=False)  # customer, assistant, human_agent
    content = Column(Text, nullable=False)
    intent = Column(String(64), nullable=True)
    confidence = Column(Float, nullable=True)
    model_used = Column(String(64), nullable=True)
    prompt_version = Column(String(32), nullable=True, default="v1.0")
    tokens_input = Column(Integer, default=0)
    tokens_output = Column(Integer, default=0)
    latency_ms = Column(Float, default=0.0)
    estimated_cost_usd = Column(Float, default=0.0)
    execution_trace = Column(JSON, default=list)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    conversation = relationship("Conversation", back_populates="messages")


class Lead(Base):
    __tablename__ = "leads"

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(String(64), ForeignKey("conversations.id"), unique=True, nullable=False, index=True)
    customer_id = Column(String(64), nullable=False, index=True)
    customer_name = Column(String(128), nullable=True)
    budget = Column(Float, nullable=True)
    vehicle_type = Column(String(32), nullable=True)
    transmission = Column(String(32), nullable=True)
    fuel_type = Column(String(32), nullable=True)
    condition = Column(String(16), nullable=True)
    down_payment = Column(Float, nullable=True)
    purchase_timeline = Column(String(64), nullable=True)
    intent = Column(String(64), nullable=True)
    intent_level = Column(String(16), default="unknown", nullable=False)  # high, medium, low, unknown
    lead_status = Column(String(32), default="new", nullable=False)  # new, nurturing, qualified, handover, closed
    missing_fields = Column(JSON, default=list)
    requires_human = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    conversation = relationship("Conversation", back_populates="lead")


class ToolExecution(Base):
    __tablename__ = "tool_executions"

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(String(64), nullable=False, index=True)
    tool_name = Column(String(64), nullable=False)
    arguments = Column(JSON, default=dict)
    result = Column(JSON, default=dict)
    success = Column(Boolean, default=True, nullable=False)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(String(64), nullable=False, index=True)
    event_type = Column(String(64), nullable=False)
    details = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class TestDriveSlot(Base):
    __tablename__ = "test_drive_slots"
    __test__ = False

    id = Column(Integer, primary_key=True, index=True)
    dealership_id = Column(Integer, default=101, nullable=False)
    date = Column(String(16), nullable=False, index=True)
    time_slot = Column(String(32), nullable=False)
    is_booked = Column(Boolean, default=False, nullable=False)
    booking_status = Column(String(32), default="available", nullable=False)  # available, pending_approval, confirmed
    customer_id = Column(String(64), nullable=True)
    vehicle_id = Column(Integer, nullable=True)


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"

    id = Column(Integer, primary_key=True, index=True)
    prompt_version = Column(String(32), nullable=False)
    total_cases = Column(Integer, nullable=False)
    classification_accuracy = Column(Float, nullable=False)
    extraction_f1 = Column(Float, nullable=False)
    escalation_recall = Column(Float, nullable=False)
    tool_success_rate = Column(Float, nullable=False)
    avg_latency_ms = Column(Float, nullable=False)
    cost_savings_percent = Column(Float, nullable=False)
    report = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
