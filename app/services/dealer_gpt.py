import re
from typing import Any
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database.models import Conversation, Lead, Message, Vehicle

FORBIDDEN_SQL_KEYWORDS = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|truncate|attach|detach|pragma|grant|revoke|exec|execute)\b",
    re.IGNORECASE,
)

SUPPORTED_QUERY_EXAMPLES = [
    "Show lead breakdown by status",
    "Show inventory count by vehicle type",
    "Average budget of leads",
    "Show escalated handover conversations",
    "In-stock vehicles under 10 lakh",
    "Show AI model usage and latency",
]


def _extract_budget_inr(question: str) -> float | None:
    q = question.lower()
    m = re.search(r"(\d+(?:\.\d+)?)\s*(crore|cr|lakh|lac|lacs|l)\b", q)
    if m:
        val = float(m.group(1))
        unit = m.group(2)
        return val * (10_000_000 if unit in ("crore", "cr") else 100_000)
    m_num = re.search(r"under\s*(?:rs\.?|inr|₹)?\s*(\d{5,8})", q)
    if m_num:
        return float(m_num.group(1))
    return None


def ask_dealer_gpt(db: Session, question: str) -> dict[str, Any]:
    """Execute one of a small set of explicitly supported, parameterized read-only ORM queries."""
    if FORBIDDEN_SQL_KEYWORDS.search(question):
        raise ValueError("Unsafe or mutating database request blocked by DealerGPT guardrails.")

    q = question.lower().strip()

    # 1. Lead status breakdown
    if any(k in q for k in ("lead", "leads")) and any(k in q for k in ("status", "breakdown", "kitne", "count", "stage")):
        results = (
            db.query(Lead.lead_status.label("label"), func.count(Lead.id).label("value"))
            .group_by(Lead.lead_status)
            .order_by(func.count(Lead.id).desc())
            .all()
        )
        rows = [{"label": r.label, "value": r.value} for r in results]
        return {
            "supported": True,
            "query_id": "lead_status_breakdown",
            "question": question,
            "summary": f"Lead breakdown by qualification status ({len(rows)} groups).",
            "columns": ["label", "value"],
            "rows": rows,
        }

    # 2. Inventory count by vehicle type
    if any(k in q for k in ("vehicle_type", "vehicle type", "body type")) or (
        any(k in q for k in ("inventory", "stock")) and any(k in q for k in ("count", "kitni", "type", "breakdown"))
    ):
        results = (
            db.query(Vehicle.vehicle_type.label("label"), func.count(Vehicle.id).label("value"))
            .filter(Vehicle.in_stock.is_(True))
            .group_by(Vehicle.vehicle_type)
            .order_by(func.count(Vehicle.id).desc())
            .all()
        )
        rows = [{"label": r.label, "value": r.value} for r in results]
        return {
            "supported": True,
            "query_id": "inventory_by_type",
            "question": question,
            "summary": f"In-stock vehicle count grouped by body type ({len(rows)} types).",
            "columns": ["label", "value"],
            "rows": rows,
        }

    # 3. Average lead budget by vehicle type
    if any(k in q for k in ("average", "avg")) and "budget" in q:
        results = (
            db.query(
                func.coalesce(Lead.vehicle_type, "Unspecified").label("label"),
                func.round(func.avg(Lead.budget), 0).label("value"),
            )
            .filter(Lead.budget.isnot(None))
            .group_by(Lead.vehicle_type)
            .all()
        )
        rows = [{"label": r.label, "value": r.value} for r in results]
        return {
            "supported": True,
            "query_id": "avg_budget_by_type",
            "question": question,
            "summary": f"Average customer budget by vehicle type ({len(rows)} groups).",
            "columns": ["label", "value"],
            "rows": rows,
        }

    # 4. Escalated handover conversations
    if any(k in q for k in ("handover", "escalat", "human")):
        results = (
            db.query(Conversation)
            .filter(Conversation.status == "human_handover")
            .order_by(Conversation.updated_at.desc())
            .limit(20)
            .all()
        )
        rows = [
            {
                "conversation_id": c.id,
                "customer_id": c.customer_id,
                "status": c.status,
                "reason": c.escalation_reason or "None",
            }
            for c in results
        ]
        return {
            "supported": True,
            "query_id": "handover_conversations",
            "question": question,
            "summary": f"Escalated conversations requiring human review ({len(rows)} found).",
            "columns": ["conversation_id", "customer_id", "status", "reason"],
            "rows": rows,
        }

    # 5. Vehicles under parameterized budget
    budget_limit = _extract_budget_inr(question)
    if budget_limit is not None and any(k in q for k in ("vehicle", "vehicles", "car", "cars", "suv", "sedan", "stock", "under", "tak")):
        results = (
            db.query(Vehicle)
            .filter(Vehicle.in_stock.is_(True), Vehicle.price <= budget_limit)
            .order_by(Vehicle.price.asc())
            .limit(15)
            .all()
        )
        rows = [
            {
                "make": v.make,
                "model": v.model,
                "variant": v.variant,
                "vehicle_type": v.vehicle_type,
                "transmission": v.transmission,
                "condition": v.condition,
                "price": v.price,
            }
            for v in results
        ]
        return {
            "supported": True,
            "query_id": "vehicles_under_budget",
            "question": question,
            "summary": f"In-stock vehicles at or below ₹{budget_limit:,.0f} ({len(rows)} found).",
            "columns": ["make", "model", "variant", "vehicle_type", "transmission", "condition", "price"],
            "rows": rows,
        }

    # 6. AI model usage & latency
    if any(k in q for k in ("model", "latency", "ai usage", "calls")):
        results = (
            db.query(
                func.coalesce(Message.model_used, "unknown").label("label"),
                func.count(Message.id).label("calls"),
                func.round(func.avg(Message.latency_ms), 2).label("avg_latency_ms"),
            )
            .filter(Message.role == "assistant")
            .group_by(Message.model_used)
            .all()
        )
        rows = [{"label": r.label, "calls": r.calls, "avg_latency_ms": r.avg_latency_ms} for r in results]
        return {
            "supported": True,
            "query_id": "model_usage",
            "question": question,
            "summary": f"AI model usage and average latency ({len(rows)} models).",
            "columns": ["label", "calls", "avg_latency_ms"],
            "rows": rows,
        }

    # Unsupported question: return clear message without silently running a default query
    return {
        "supported": False,
        "query_id": None,
        "question": question,
        "summary": (
            "This question is outside DealerGPT's supported read-only queries. "
            "Try one of: " + "; ".join(SUPPORTED_QUERY_EXAMPLES)
        ),
        "columns": [],
        "rows": [],
    }
