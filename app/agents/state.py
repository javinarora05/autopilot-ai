from typing import Any, Optional, TypedDict


class AgentState(TypedDict):
    conversation_id: str
    customer_id: str
    message: str
    history: list[dict[str, str]]
    intent: Optional[str]
    confidence: float
    lead_data: dict[str, Any]
    lead_status: str
    inventory_results: list[dict[str, Any]]
    emi_result: Optional[dict[str, Any]]
    test_drive_slots: list[dict[str, Any]]
    policy_results: list[dict[str, Any]]
    tool_calls: list[dict[str, Any]]
    execution_trace: list[str]
    response: Optional[str]
    requires_human: bool
    escalation_reason: Optional[str]
    model_used: str
    tokens_input: int
    tokens_output: int
    total_latency_ms: float
    estimated_cost_usd: float
    errors: list[str]
    force_model_tier: Optional[str]
