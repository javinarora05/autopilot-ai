from typing import Literal, Optional
from pydantic import BaseModel, Field


IntentType = Literal[
    "purchase_inquiry",
    "price_inquiry",
    "test_drive",
    "financing_inquiry",
    "service_inquiry",
    "spam_irrelevant",
]

IntentLevel = Literal["high", "medium", "low", "unknown"]


class LeadInfo(BaseModel):
    customer_name: Optional[str] = None
    budget: Optional[float] = Field(default=None, ge=0)
    vehicle_type: Optional[str] = None
    transmission: Optional[str] = None
    fuel_type: Optional[str] = None
    condition: Optional[str] = None
    down_payment: Optional[float] = Field(default=None, ge=0)
    purchase_timeline: Optional[str] = None
    intent: IntentLevel = "unknown"
    missing_fields: list[str] = Field(default_factory=list)


class IntentClassificationResult(BaseModel):
    intent: IntentType
    confidence: float = Field(ge=0.0, le=1.0)
    is_angry_or_escalation_requested: bool = False
    reasoning: str = ""


class AgentResponse(BaseModel):
    message: str
    intent: str
    requires_human: bool
    confidence: float
    lead: LeadInfo
