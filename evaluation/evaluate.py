import json
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agents.graph import build_agent_graph
from app.config import settings
from app.database.seed import seed_database
from app.database.session import Base

DATASET_PATH = Path(__file__).parent / "dataset.jsonl"

EXTRACTION_FIELDS = [
    ("expected_budget", "budget"),
    ("expected_vehicle_type", "vehicle_type"),
    ("expected_transmission", "transmission"),
    ("expected_fuel_type", "fuel_type"),
    ("expected_condition", "condition"),
    ("expected_down_payment", "down_payment"),
]


def load_dataset(path: Path = DATASET_PATH) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _evaluate_strategy(
    dataset: list[dict[str, Any]],
    force_model_tier: Optional[str],
) -> dict[str, Any]:
    eval_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eval_engine)
    EvalSession = sessionmaker(bind=eval_engine)
    db = EvalSession()
    seed_database(db)

    graph = build_agent_graph(db)

    total = len(dataset)
    correct_intent = 0

    expected_fields_count = 0
    extracted_fields_count = 0
    correct_extracted_count = 0

    expected_escalations = 0
    correct_escalations = 0
    false_escalations = 0

    total_tool_attempts = 0
    successful_tool_calls = 0

    total_latency_ms = 0.0
    total_estimated_cost_usd = 0.0
    failures: list[dict[str, Any]] = []

    for idx, row in enumerate(dataset):
        state = {
            "conversation_id": f"eval_{force_model_tier or 'router'}_{idx}",
            "customer_id": f"eval_cust_{idx}",
            "message": row["message"],
            "history": [],
            "intent": None,
            "confidence": 0.0,
            "lead_data": {},
            "lead_status": "new",
            "inventory_results": [],
            "emi_result": None,
            "test_drive_slots": [],
            "policy_results": [],
            "tool_calls": [],
            "execution_trace": [],
            "response": None,
            "requires_human": False,
            "escalation_reason": None,
            "model_used": force_model_tier or "router",
            "tokens_input": 0,
            "tokens_output": 0,
            "total_latency_ms": 0.0,
            "estimated_cost_usd": 0.0,
            "errors": [],
            "force_model_tier": force_model_tier,
        }

        result = graph.invoke(state)

        pred_intent = result.get("intent")
        if pred_intent == row["expected_intent"]:
            correct_intent += 1
        else:
            failures.append({
                "index": idx,
                "type": "intent_mismatch",
                "message": row["message"],
                "expected": row["expected_intent"],
                "actual": pred_intent,
            })

        lead_data = result.get("lead_data", {})
        for exp_key, lead_key in EXTRACTION_FIELDS:
            exp_val = row.get(exp_key)
            act_val = lead_data.get(lead_key)
            if exp_val is not None:
                expected_fields_count += 1
            if act_val is not None:
                extracted_fields_count += 1
            if exp_val is not None and act_val is not None:
                if str(exp_val).lower() == str(act_val).lower() or exp_val == act_val:
                    correct_extracted_count += 1

        should_esc = bool(row.get("should_escalate", False))
        did_esc = bool(result.get("requires_human", False))
        if should_esc:
            expected_escalations += 1
            if did_esc:
                correct_escalations += 1
            else:
                failures.append({
                    "index": idx,
                    "type": "missed_escalation",
                    "message": row["message"],
                })
        elif did_esc:
            false_escalations += 1

        for tc in result.get("tool_calls", []):
            total_tool_attempts += 1
            if tc.get("success"):
                successful_tool_calls += 1

        total_latency_ms += float(result.get("total_latency_ms", 0.0))
        total_estimated_cost_usd += float(result.get("estimated_cost_usd", 0.0))

    db.close()

    classification_accuracy = round(correct_intent / total, 4) if total else 0.0
    precision = (
        round(correct_extracted_count / extracted_fields_count, 4)
        if extracted_fields_count
        else 1.0
    )
    recall = (
        round(correct_extracted_count / expected_fields_count, 4)
        if expected_fields_count
        else 1.0
    )
    f1 = (
        round(2 * precision * recall / (precision + recall), 4)
        if (precision + recall) > 0
        else 0.0
    )
    escalation_recall = (
        round(correct_escalations / expected_escalations, 4)
        if expected_escalations
        else 1.0
    )
    tool_success_rate = (
        round(successful_tool_calls / total_tool_attempts, 4)
        if total_tool_attempts
        else 1.0
    )
    avg_latency_ms = round(total_latency_ms / total, 2) if total else 0.0
    avg_cost_usd = round(total_estimated_cost_usd / total, 6) if total else 0.0

    return {
        "total_cases": total,
        "classification_accuracy": classification_accuracy,
        "extraction_precision": precision,
        "extraction_recall": recall,
        "extraction_f1": f1,
        "escalation_recall": escalation_recall,
        "false_escalations": false_escalations,
        "tool_success_rate": tool_success_rate,
        "avg_latency_ms": avg_latency_ms,
        "avg_estimated_cost_per_request_usd": avg_cost_usd,
        "total_estimated_cost_usd": round(total_estimated_cost_usd, 6),
        "failures": failures[:10],
    }


def run_evaluation(dataset_path: Path = DATASET_PATH) -> dict[str, Any]:
    dataset = load_dataset(dataset_path)

    router_res = _evaluate_strategy(dataset, force_model_tier=None)
    small_res = _evaluate_strategy(dataset, force_model_tier="small_model")
    strong_res = _evaluate_strategy(dataset, force_model_tier="strong_model")

    router_cost = router_res["total_estimated_cost_usd"]
    strong_cost = strong_res["total_estimated_cost_usd"]
    cost_savings_pct = (
        round((1 - (router_cost / strong_cost)) * 100, 2)
        if strong_cost > 0
        else 0.0
    )

    provider = settings.resolved_provider
    return {
        **router_res,
        "provider": provider,
        "cost_is_estimated": True,
        "router_total_estimated_cost_usd": router_cost,
        "small_only_total_estimated_cost_usd": small_res["total_estimated_cost_usd"],
        "strong_only_total_estimated_cost_usd": strong_cost,
        "cost_savings_percent": cost_savings_pct,
        "model_comparison": [
            {
                "strategy": "Model Router (Hybrid)",
                "total_estimated_cost_usd": router_res["total_estimated_cost_usd"],
                "accuracy": router_res["classification_accuracy"],
                "f1": router_res["extraction_f1"],
                "avg_latency_ms": router_res["avg_latency_ms"],
            },
            {
                "strategy": "Small Model Only",
                "total_estimated_cost_usd": small_res["total_estimated_cost_usd"],
                "accuracy": small_res["classification_accuracy"],
                "f1": small_res["extraction_f1"],
                "avg_latency_ms": small_res["avg_latency_ms"],
            },
            {
                "strategy": "Strong Model Only",
                "total_estimated_cost_usd": strong_res["total_estimated_cost_usd"],
                "accuracy": strong_res["classification_accuracy"],
                "f1": strong_res["extraction_f1"],
                "avg_latency_ms": strong_res["avg_latency_ms"],
            },
        ],
    }


if __name__ == "__main__":
    report = run_evaluation()
    print(json.dumps(report, indent=2))
