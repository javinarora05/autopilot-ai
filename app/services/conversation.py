import threading
import time
from contextlib import nullcontext
from typing import Any
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.graph import build_agent_graph
from app.database.models import AuditLog, Conversation, Lead, Message, ToolExecution
from app.llm.prompts import PROMPT_VERSION
from app.schemas.conversation import ChatRequest, ChatResponse
from app.schemas.lead import LeadInfo

_IDEM_REGISTRY_LOCK = threading.Lock()
_IDEM_LOCKS: dict[tuple[str, str], threading.Lock] = {}


def _get_idempotency_lock(conversation_id: str, idempotency_key: str) -> threading.Lock:
    key = (conversation_id, idempotency_key)
    with _IDEM_REGISTRY_LOCK:
        lock = _IDEM_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _IDEM_LOCKS[key] = lock
        return lock


def _lead_to_dict(lead: Lead | None) -> dict[str, Any]:
    if not lead:
        return {
            "customer_name": None,
            "budget": None,
            "vehicle_type": None,
            "transmission": None,
            "fuel_type": None,
            "condition": None,
            "down_payment": None,
            "purchase_timeline": None,
            "intent": "unknown",
            "missing_fields": ["budget", "vehicle_type", "condition"],
        }
    return {
        "customer_name": lead.customer_name,
        "budget": lead.budget,
        "vehicle_type": lead.vehicle_type,
        "transmission": lead.transmission,
        "fuel_type": lead.fuel_type,
        "condition": lead.condition,
        "down_payment": lead.down_payment,
        "purchase_timeline": lead.purchase_timeline,
        "intent": lead.intent_level or "unknown",
        "missing_fields": lead.missing_fields or [],
    }


def _build_duplicate_response(db: Session, req: ChatRequest, existing_msg: Message) -> ChatResponse:
    conv = db.query(Conversation).filter(Conversation.id == req.conversation_id).first()
    lead = db.query(Lead).filter(Lead.conversation_id == req.conversation_id).first()
    paired_ai = (
        db.query(Message)
        .filter(
            Message.conversation_id == req.conversation_id,
            Message.role != "customer",
            Message.id > existing_msg.id,
        )
        .order_by(Message.id.asc())
        .first()
    )
    return ChatResponse(
        conversation_id=req.conversation_id,
        intent=(paired_ai.intent if paired_ai else None) or (lead.intent if lead else None) or "purchase_inquiry",
        lead_status=lead.lead_status if lead else "new",
        response=paired_ai.content if paired_ai else "Request already processed.",
        requires_human=(conv.status == "human_handover") if conv else False,
        escalation_reason=conv.escalation_reason if conv else None,
        confidence=(paired_ai.confidence if paired_ai and paired_ai.confidence is not None else 1.0),
        model_used=(paired_ai.model_used if paired_ai else None) or "cached",
        latency_ms=0.0,
        estimated_cost_usd=0.0,
        lead=LeadInfo(**_lead_to_dict(lead)),
        inventory_matches=[],
        execution_trace=(paired_ai.execution_trace if paired_ai else None) or [],
        duplicate_request=True,
    )


def process_chat_message(db: Session, req: ChatRequest) -> ChatResponse:
    lock_ctx = (
        _get_idempotency_lock(req.conversation_id, req.idempotency_key)
        if req.idempotency_key
        else nullcontext()
    )
    with lock_ctx:
        return _process_chat_message_locked(db, req)


def _process_chat_message_locked(db: Session, req: ChatRequest) -> ChatResponse:
    t0 = time.perf_counter()

    # 1. Scoped idempotency check
    if req.idempotency_key:
        existing_msg = (
            db.query(Message)
            .filter(
                Message.conversation_id == req.conversation_id,
                Message.idempotency_key == req.idempotency_key,
            )
            .first()
        )
        if existing_msg:
            return _build_duplicate_response(db, req, existing_msg)

    # 2. Ensure conversation & lead exist
    conv = db.query(Conversation).filter(Conversation.id == req.conversation_id).first()
    if not conv:
        conv = Conversation(id=req.conversation_id, customer_id=req.customer_id, status="ai_active")
        db.add(conv)
        db.flush()

    lead = db.query(Lead).filter(Lead.conversation_id == req.conversation_id).first()
    if not lead:
        lead = Lead(
            conversation_id=req.conversation_id,
            customer_id=req.customer_id,
            lead_status="new",
            intent_level="unknown",
            missing_fields=["budget", "vehicle_type", "condition"],
        )
        db.add(lead)
        db.flush()

    # 3. Build bounded prior history before inserting current message
    history = [
        {"role": m.role, "content": m.content}
        for m in db.query(Message)
        .filter(Message.conversation_id == req.conversation_id)
        .order_by(Message.id.asc())
        .all()
    ][-6:]

    # 4. Persist incoming customer message (catch DB uniqueness race cleanly)
    cust_msg = Message(
        conversation_id=req.conversation_id,
        idempotency_key=req.idempotency_key,
        role="customer",
        content=req.message,
        prompt_version=PROMPT_VERSION,
    )
    db.add(cust_msg)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        if req.idempotency_key:
            existing_msg = (
                db.query(Message)
                .filter(
                    Message.conversation_id == req.conversation_id,
                    Message.idempotency_key == req.idempotency_key,
                )
                .first()
            )
            if existing_msg:
                return _build_duplicate_response(db, req, existing_msg)
        raise

    # 4. If human owns conversation, pause AI automated responses
    if conv.status == "human_handover":
        db.add(
            AuditLog(
                conversation_id=req.conversation_id,
                event_type="ai_paused_human_handover",
                details={"message": req.message},
            )
        )
        db.commit()
        return ChatResponse(
            conversation_id=req.conversation_id,
            intent=lead.intent or "purchase_inquiry",
            lead_status="handover",
            response="Your conversation is currently with a dealership advisor. They will respond shortly.",
            requires_human=True,
            escalation_reason=conv.escalation_reason,
            confidence=1.0,
            model_used="none (human_handover)",
            latency_ms=round((time.perf_counter() - t0) * 1000, 2),
            estimated_cost_usd=0.0,
            lead=LeadInfo(**_lead_to_dict(lead)),
            inventory_matches=[],
        )

    # 6. Invoke LangGraph workflow with bounded prior history
    graph = build_agent_graph(db)
    initial_state = {
        "conversation_id": req.conversation_id,
        "customer_id": req.customer_id,
        "message": req.message,
        "history": history,
        "intent": None,
        "confidence": 0.0,
        "lead_data": _lead_to_dict(lead),
        "lead_status": lead.lead_status,
        "inventory_results": [],
        "emi_result": None,
        "test_drive_slots": [],
        "policy_results": [],
        "tool_calls": [],
        "execution_trace": [],
        "response": None,
        "requires_human": False,
        "escalation_reason": None,
        "model_used": "small_model",
        "tokens_input": 0,
        "tokens_output": 0,
        "total_latency_ms": 0.0,
        "estimated_cost_usd": 0.0,
        "errors": [],
        "force_model_tier": None,
    }

    final_state = graph.invoke(initial_state)
    total_latency_ms = round((time.perf_counter() - t0) * 1000, 2)

    # 6. Persist updated lead
    ld = final_state.get("lead_data", {})
    lead.customer_name = ld.get("customer_name")
    lead.budget = ld.get("budget")
    lead.vehicle_type = ld.get("vehicle_type")
    lead.transmission = ld.get("transmission")
    lead.fuel_type = ld.get("fuel_type")
    lead.condition = ld.get("condition")
    lead.down_payment = ld.get("down_payment")
    lead.purchase_timeline = ld.get("purchase_timeline")
    lead.intent = final_state.get("intent")
    lead.intent_level = ld.get("intent", "unknown")
    lead.lead_status = final_state.get("lead_status", lead.lead_status)
    lead.missing_fields = ld.get("missing_fields", [])
    lead.requires_human = bool(final_state.get("requires_human", False))

    if final_state.get("requires_human"):
        conv.status = "human_handover"
        conv.escalation_reason = final_state.get("escalation_reason")

    # 7. Persist tool executions & audit logs
    for tc in final_state.get("tool_calls", []):
        db.add(
            ToolExecution(
                conversation_id=req.conversation_id,
                tool_name=tc["tool_name"],
                arguments=tc.get("arguments", {}),
                result=tc.get("result", {}),
                success=tc.get("success", True),
                error_message=tc.get("error_message"),
            )
        )

    if final_state.get("errors"):
        db.add(
            AuditLog(
                conversation_id=req.conversation_id,
                event_type="guardrail_or_error",
                details={
                    "errors": final_state["errors"],
                    "escalation_reason": final_state.get("escalation_reason"),
                },
            )
        )

    # 8. Persist assistant message
    ai_msg = Message(
        conversation_id=req.conversation_id,
        role="assistant",
        content=final_state.get("response") or "",
        intent=final_state.get("intent"),
        confidence=final_state.get("confidence", 0.0),
        model_used=final_state.get("model_used"),
        prompt_version=PROMPT_VERSION,
        tokens_input=final_state.get("tokens_input", 0),
        tokens_output=final_state.get("tokens_output", 0),
        latency_ms=total_latency_ms,
        estimated_cost_usd=final_state.get("estimated_cost_usd", 0.0),
        execution_trace=final_state.get("execution_trace", []),
    )
    db.add(ai_msg)
    db.commit()

    return ChatResponse(
        conversation_id=req.conversation_id,
        intent=final_state.get("intent") or "purchase_inquiry",
        lead_status=lead.lead_status,
        response=final_state.get("response") or "",
        requires_human=bool(final_state.get("requires_human", False)),
        escalation_reason=final_state.get("escalation_reason"),
        confidence=round(float(final_state.get("confidence", 0.0)), 3),
        model_used=final_state.get("model_used", "unknown"),
        latency_ms=total_latency_ms,
        estimated_cost_usd=float(final_state.get("estimated_cost_usd", 0.0)),
        lead=LeadInfo(**_lead_to_dict(lead)),
        inventory_matches=final_state.get("inventory_results", []),
        execution_trace=final_state.get("execution_trace", []),
    )
