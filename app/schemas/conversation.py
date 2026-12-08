from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field
from app.schemas.lead import LeadInfo


class ChatRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, max_length=64)
    customer_id: str = Field(..., min_length=1, max_length=64)
    message: str = Field(..., min_length=1, max_length=2000)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class ChatResponse(BaseModel):
    conversation_id: str
    intent: str
    lead_status: str
    response: str
    requires_human: bool
    escalation_reason: Optional[str] = None
    confidence: float
    model_used: str
    latency_ms: float
    estimated_cost_usd: float
    lead: LeadInfo
    inventory_matches: list[dict[str, Any]] = Field(default_factory=list)
    execution_trace: list[str] = Field(default_factory=list)
    duplicate_request: bool = False


class DealerGPTRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=500)


class TestDriveBookRequest(BaseModel):
    slot_id: int
    customer_id: str = Field(..., min_length=1, max_length=64)
    vehicle_id: Optional[int] = None


class LeadUpdateRequest(BaseModel):
    customer_name: Optional[str] = None
    budget: Optional[float] = None
    vehicle_type: Optional[str] = None
    transmission: Optional[str] = None
    fuel_type: Optional[str] = None
    condition: Optional[str] = None
    down_payment: Optional[float] = None
    purchase_timeline: Optional[str] = None
    lead_status: Optional[str] = None


class HandoverRequest(BaseModel):
    reason: str = "Manual escalation by dealership staff"


class HumanReplyRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    agent_name: str = "Sales Advisor"


class MessageOut(BaseModel):
    id: int
    role: str
    content: str
    intent: Optional[str] = None
    confidence: Optional[float] = None
    model_used: Optional[str] = None
    latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0
    created_at: datetime

    model_config = {"from_attributes": True}
