from typing import Any
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database.models import AuditLog, Conversation, Lead, Message, ToolExecution


def get_system_metrics(db: Session) -> dict[str, Any]:
    total_conversations = db.query(func.count(Conversation.id)).scalar() or 0
    handover_count = (
        db.query(func.count(Conversation.id))
        .filter(Conversation.status == "human_handover")
        .scalar()
        or 0
    )
    total_leads = db.query(func.count(Lead.id)).scalar() or 0
    qualified_leads = (
        db.query(func.count(Lead.id))
        .filter(Lead.lead_status == "qualified")
        .scalar()
        or 0
    )

    ai_messages = db.query(Message).filter(Message.role == "assistant").all()
    total_ai_responses = len(ai_messages)
    avg_latency_ms = (
        round(sum(m.latency_ms for m in ai_messages) / total_ai_responses, 2)
        if total_ai_responses
        else 0.0
    )
    total_cost_usd = round(sum(m.estimated_cost_usd for m in ai_messages), 6)
    avg_cost_usd = (
        round(total_cost_usd / total_ai_responses, 6) if total_ai_responses else 0.0
    )

    total_tool_calls = db.query(func.count(ToolExecution.id)).scalar() or 0
    successful_tool_calls = (
        db.query(func.count(ToolExecution.id))
        .filter(ToolExecution.success.is_(True))
        .scalar()
        or 0
    )
    tool_success_rate = (
        round(successful_tool_calls / total_tool_calls, 4) if total_tool_calls else 1.0
    )

    guardrail_triggers = db.query(func.count(AuditLog.id)).scalar() or 0

    return {
        "total_conversations": total_conversations,
        "handover_count": handover_count,
        "escalation_rate": round(handover_count / total_conversations, 4) if total_conversations else 0.0,
        "total_leads": total_leads,
        "qualified_leads": qualified_leads,
        "total_ai_responses": total_ai_responses,
        "avg_latency_ms": avg_latency_ms,
        "total_cost_usd": total_cost_usd,
        "avg_cost_per_response_usd": avg_cost_usd,
        "total_tool_calls": total_tool_calls,
        "tool_success_rate": tool_success_rate,
        "guardrail_triggers": guardrail_triggers,
    }
