import logging
from typing import Any
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from app.agents.state import AgentState
from app.guardrails.validator import validate_input, validate_output
from app.llm.client import LLMClient
from app.llm.model_router import select_model
from app.tools.emi import calculate_emi
from app.tools.inventory import search_inventory
from app.tools.rag import search_dealership_policies
from app.tools.test_drive import check_test_drive_slots

llm_client = LLMClient()


def _merge_lead_data(existing: dict[str, Any], extracted: dict[str, Any]) -> dict[str, Any]:
    """Merge newly extracted lead fields into existing state without overwriting known values with None."""
    merged = dict(existing or {})
    for key, val in extracted.items():
        if key == "missing_fields":
            continue
        if key == "intent":
            if val != "unknown" or not merged.get("intent"):
                merged["intent"] = val
            continue
        if val is not None:
            merged[key] = val
        elif key not in merged:
            merged[key] = None

    missing = []
    for req_field in ("budget", "vehicle_type", "condition"):
        if merged.get(req_field) is None:
            missing.append(req_field)
    merged["missing_fields"] = missing
    return merged


def guard_input_node(state: AgentState) -> dict[str, Any]:
    trace = list(state.get("execution_trace", [])) + ["guard_input"]
    guard = validate_input(state["message"])
    if not guard.passed:
        return {
            "execution_trace": trace,
            "requires_human": guard.requires_human,
            "escalation_reason": guard.reason,
            "intent": state.get("intent") or "purchase_inquiry",
            "confidence": 1.0,
            "errors": state.get("errors", []) + guard.violations,
        }
    return {"execution_trace": trace}


def classify_intent_node(state: AgentState) -> dict[str, Any]:
    trace = list(state.get("execution_trace", [])) + ["classify"]
    selection = select_model("classification", state["message"], force_tier=state.get("force_model_tier"))
    result, metrics = llm_client.classify_intent(
        state["message"],
        selection,
        history=state.get("history", []),
    )

    updates: dict[str, Any] = {
        "execution_trace": trace,
        "intent": result.intent,
        "confidence": result.confidence,
        "model_used": metrics.model_used,
        "tokens_input": state.get("tokens_input", 0) + metrics.tokens_input,
        "tokens_output": state.get("tokens_output", 0) + metrics.tokens_output,
        "total_latency_ms": round(state.get("total_latency_ms", 0.0) + metrics.latency_ms, 2),
        "estimated_cost_usd": round(state.get("estimated_cost_usd", 0.0) + metrics.estimated_cost_usd, 6),
    }

    if result.is_angry_or_escalation_requested:
        updates["requires_human"] = True
        updates["escalation_reason"] = "Customer requested human or expressed dissatisfaction"

    return updates


def extract_lead_node(state: AgentState) -> dict[str, Any]:
    trace = list(state.get("execution_trace", [])) + ["extract"]
    selection = select_model("extraction", state["message"], force_tier=state.get("force_model_tier"))
    extracted, metrics = llm_client.extract_lead(
        state["message"],
        selection,
        history=state.get("history", []),
    )
    merged = _merge_lead_data(state.get("lead_data", {}), extracted.model_dump())

    return {
        "execution_trace": trace,
        "lead_data": merged,
        "tokens_input": state.get("tokens_input", 0) + metrics.tokens_input,
        "tokens_output": state.get("tokens_output", 0) + metrics.tokens_output,
        "total_latency_ms": round(state.get("total_latency_ms", 0.0) + metrics.latency_ms, 2),
        "estimated_cost_usd": round(state.get("estimated_cost_usd", 0.0) + metrics.estimated_cost_usd, 6),
    }


def qualify_lead_node(state: AgentState) -> dict[str, Any]:
    trace = list(state.get("execution_trace", [])) + ["qualify"]
    intent = state.get("intent")
    confidence = state.get("confidence", 0.0)
    lead = state.get("lead_data", {})

    if state.get("requires_human"):
        return {"execution_trace": trace, "lead_status": "handover"}

    if intent == "service_inquiry":
        return {
            "execution_trace": trace,
            "requires_human": True,
            "escalation_reason": "Service inquiry routed to dealership service advisor",
            "lead_status": "handover",
        }

    if confidence < 0.65:
        return {
            "execution_trace": trace,
            "requires_human": True,
            "escalation_reason": f"Low agent confidence ({confidence:.2f})",
            "lead_status": "handover",
        }

    if lead.get("budget") is not None and lead.get("vehicle_type") is not None:
        status = "qualified"
    elif lead.get("budget") is not None or lead.get("vehicle_type") is not None:
        status = "nurturing"
    else:
        status = "new"

    return {"execution_trace": trace, "lead_status": status}


def make_tools_node(db: Session):
    def run_tools_node(state: AgentState) -> dict[str, Any]:
        lead = state.get("lead_data", {})
        intent = state.get("intent")
        tool_calls: list[dict[str, Any]] = list(state.get("tool_calls", []))
        inventory_results: list[dict[str, Any]] = []
        emi_result = None
        test_drive_slots: list[dict[str, Any]] = []

        # 1. Inventory search when budget or vehicle_type is present
        if intent in ("purchase_inquiry", "price_inquiry", "financing_inquiry", "test_drive") and (
            lead.get("budget") is not None or lead.get("vehicle_type") is not None
        ):
            args = {
                "budget": lead.get("budget"),
                "vehicle_type": lead.get("vehicle_type"),
                "transmission": lead.get("transmission"),
                "fuel_type": lead.get("fuel_type"),
                "condition": lead.get("condition"),
            }
            try:
                inventory_results = search_inventory(db=db, **args)
                tool_calls.append({
                    "tool_name": "search_inventory",
                    "arguments": args,
                    "result": {"count": len(inventory_results), "vehicles": [v["model"] for v in inventory_results]},
                    "success": True,
                    "error_message": None,
                })
            except Exception as exc:
                db.rollback()
                logger.warning("Tool search_inventory failed: %s", type(exc).__name__)
                tool_calls.append({
                    "tool_name": "search_inventory",
                    "arguments": args,
                    "result": {},
                    "success": False,
                    "error_message": "Inventory lookup failed",
                })

        # 2. Deterministic EMI calculation
        if intent == "financing_inquiry" or lead.get("down_payment") is not None or "emi" in state["message"].lower():
            base_price = (
                inventory_results[0]["price"]
                if inventory_results
                else (lead.get("budget") or 1_000_000)
            )
            dp = lead.get("down_payment") or 0.0
            principal = max(100_000.0, float(base_price) - float(dp))
            emi_args = {"principal": principal, "annual_rate": 9.0, "months": 60}
            try:
                emi_result = calculate_emi(**emi_args)
                tool_calls.append({
                    "tool_name": "calculate_emi",
                    "arguments": emi_args,
                    "result": emi_result,
                    "success": True,
                    "error_message": None,
                })
            except Exception as exc:
                tool_calls.append({
                    "tool_name": "calculate_emi",
                    "arguments": emi_args,
                    "result": {},
                    "success": False,
                    "error_message": str(exc),
                })

        # 3. Test drive slot lookup
        if intent == "test_drive":
            td_args = {"dealership_id": 101}
            try:
                test_drive_slots = check_test_drive_slots(db=db, **td_args)
                tool_calls.append({
                    "tool_name": "check_test_drive_slots",
                    "arguments": td_args,
                    "result": {"available_count": len(test_drive_slots)},
                    "success": True,
                    "error_message": None,
                })
            except Exception as exc:
                db.rollback()
                logger.warning("Tool check_test_drive_slots failed: %s", type(exc).__name__)
                tool_calls.append({
                    "tool_name": "check_test_drive_slots",
                    "arguments": td_args,
                    "result": {},
                    "success": False,
                    "error_message": "Test-drive slot lookup failed",
                })

        # 4. Dealership policy / FAQ RAG retrieval
        policy_results = search_dealership_policies(state["message"])
        if policy_results:
            tool_calls.append({
                "tool_name": "search_dealership_policies",
                "arguments": {"query": state["message"]},
                "result": {"matched_policies": [p["id"] for p in policy_results]},
                "success": True,
                "error_message": None,
            })

        return {
            "execution_trace": list(state.get("execution_trace", [])) + ["tools"],
            "inventory_results": inventory_results,
            "emi_result": emi_result,
            "test_drive_slots": test_drive_slots,
            "policy_results": policy_results,
            "tool_calls": tool_calls,
        }

    return run_tools_node


def draft_response_node(state: AgentState) -> dict[str, Any]:
    trace = list(state.get("execution_trace", [])) + ["draft"]
    selection = select_model(
        "response_generation",
        state["message"],
        confidence=state.get("confidence"),
        force_tier=state.get("force_model_tier"),
    )
    reply, metrics = llm_client.draft_response(
        user_message=state["message"],
        lead_data=state.get("lead_data", {}),
        inventory_results=state.get("inventory_results", []),
        emi_info=state.get("emi_result"),
        test_drive_slots=state.get("test_drive_slots", []),
        intent=state.get("intent") or "purchase_inquiry",
        selection=selection,
        history=state.get("history", []),
    )
    policy_results = state.get("policy_results", [])
    if policy_results and len(reply) < 500:
        reply = f"{reply} ({policy_results[0]['title']}: {policy_results[0]['content']})"
    return {
        "execution_trace": trace,
        "response": reply,
        "model_used": metrics.model_used,
        "tokens_input": state.get("tokens_input", 0) + metrics.tokens_input,
        "tokens_output": state.get("tokens_output", 0) + metrics.tokens_output,
        "total_latency_ms": round(state.get("total_latency_ms", 0.0) + metrics.latency_ms, 2),
        "estimated_cost_usd": round(state.get("estimated_cost_usd", 0.0) + metrics.estimated_cost_usd, 6),
    }


def validate_response_node(state: AgentState) -> dict[str, Any]:
    trace = list(state.get("execution_trace", [])) + ["validate"]
    guard = validate_output(
        response_text=state.get("response") or "",
        inventory_results=state.get("inventory_results", []),
        emi_result=state.get("emi_result"),
    )
    if not guard.passed:
        return {
            "execution_trace": trace,
            "requires_human": True,
            "escalation_reason": guard.reason,
            "errors": state.get("errors", []) + guard.violations,
        }
    return {"execution_trace": trace}


def human_handover_node(state: AgentState) -> dict[str, Any]:
    trace = list(state.get("execution_trace", [])) + ["human"]
    reason = state.get("escalation_reason") or "Escalated to dealership advisor"
    return {
        "execution_trace": trace,
        "requires_human": True,
        "lead_status": "handover",
        "response": (
            f"I'm connecting you with a senior dealership advisor who can assist you further "
            f"({reason}). A human representative will reply shortly."
        ),
    }
