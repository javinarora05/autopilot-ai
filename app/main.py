from contextlib import asynccontextmanager
import hmac
import logging
from typing import Any, Optional
import uuid

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database.models import (
    AuditLog,
    Conversation,
    EvaluationRun,
    Lead,
    Message,
    TestDriveSlot,
    ToolExecution,
    Vehicle,
)
from app.database.seed import seed_database
from app.database.session import Base, SessionLocal, engine, get_db
from app.llm.prompts import PROMPT_VERSION
from app.schemas.conversation import (
    ChatRequest,
    ChatResponse,
    DealerGPTRequest,
    HandoverRequest,
    HumanReplyRequest,
    LeadUpdateRequest,
    TestDriveBookRequest,
)
from app.security import require_admin_auth, verify_whatsapp_signature
from app.services.conversation import process_chat_message
from app.services.dealer_gpt import ask_dealer_gpt
from app.services.evaluation import get_system_metrics
from app.tools.inventory import search_inventory
from app.tools.test_drive import approve_test_drive_booking, request_test_drive_booking

logger = logging.getLogger(__name__)
ASYNC_JOBS: dict[str, dict[str, Any]] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_database(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="AutoPilot AI — Dealership Sales Agent",
    description="Multilingual (English/Hinglish) autonomous automotive dealership sales agent with LangGraph, guardrails, model routing, and evaluation.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "autopilot-ai"}


@app.post("/api/chat", response_model=ChatResponse)
def chat_endpoint(req: ChatRequest, db: Session = Depends(get_db)):
    return process_chat_message(db, req)


@app.get("/api/conversations", dependencies=[Depends(require_admin_auth)])
def list_conversations(db: Session = Depends(get_db)):
    convs = db.query(Conversation).order_by(Conversation.updated_at.desc()).all()
    return [
        {
            "id": c.id,
            "customer_id": c.customer_id,
            "status": c.status,
            "escalation_reason": c.escalation_reason,
            "created_at": c.created_at,
            "updated_at": c.updated_at,
        }
        for c in convs
    ]


@app.get("/api/conversations/{conversation_id}", dependencies=[Depends(require_admin_auth)])
def get_conversation(conversation_id: str, db: Session = Depends(get_db)):
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.id.asc())
        .all()
    )
    tools = (
        db.query(ToolExecution)
        .filter(ToolExecution.conversation_id == conversation_id)
        .order_by(ToolExecution.id.asc())
        .all()
    )
    return {
        "id": conv.id,
        "customer_id": conv.customer_id,
        "status": conv.status,
        "escalation_reason": conv.escalation_reason,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "intent": m.intent,
                "confidence": m.confidence,
                "model_used": m.model_used,
                "latency_ms": m.latency_ms,
                "estimated_cost_usd": m.estimated_cost_usd,
                "execution_trace": m.execution_trace or [],
                "created_at": m.created_at,
            }
            for m in messages
        ],
        "tool_executions": [
            {
                "id": t.id,
                "tool_name": t.tool_name,
                "arguments": t.arguments,
                "result": t.result,
                "success": t.success,
            }
            for t in tools
        ],
    }


@app.get("/api/leads", dependencies=[Depends(require_admin_auth)])
def list_leads(db: Session = Depends(get_db)):
    leads = db.query(Lead).order_by(Lead.updated_at.desc()).all()
    return [
        {
            "id": l.id,
            "conversation_id": l.conversation_id,
            "customer_id": l.customer_id,
            "customer_name": l.customer_name,
            "budget": l.budget,
            "vehicle_type": l.vehicle_type,
            "transmission": l.transmission,
            "fuel_type": l.fuel_type,
            "condition": l.condition,
            "down_payment": l.down_payment,
            "purchase_timeline": l.purchase_timeline,
            "intent": l.intent,
            "intent_level": l.intent_level,
            "lead_status": l.lead_status,
            "missing_fields": l.missing_fields,
            "requires_human": l.requires_human,
            "updated_at": l.updated_at,
        }
        for l in leads
    ]


@app.get("/api/leads/{lead_id}", dependencies=[Depends(require_admin_auth)])
def get_lead(lead_id: int, db: Session = Depends(get_db)):
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


@app.patch("/api/leads/{lead_id}", dependencies=[Depends(require_admin_auth)])
def update_lead(lead_id: int, payload: LeadUpdateRequest, db: Session = Depends(get_db)):
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(lead, field, value)
    db.commit()
    db.refresh(lead)
    return lead


@app.post("/api/handover/{conversation_id}", dependencies=[Depends(require_admin_auth)])
def escalate_to_human(
    conversation_id: str,
    payload: HandoverRequest = HandoverRequest(),
    db: Session = Depends(get_db),
):
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    conv.status = "human_handover"
    conv.escalation_reason = payload.reason
    lead = db.query(Lead).filter(Lead.conversation_id == conversation_id).first()
    if lead:
        lead.requires_human = True
        lead.lead_status = "handover"
    db.add(
        AuditLog(
            conversation_id=conversation_id,
            event_type="manual_handover",
            details={"reason": payload.reason},
        )
    )
    db.commit()
    return {"conversation_id": conversation_id, "status": conv.status, "reason": conv.escalation_reason}


@app.post("/api/handover/{conversation_id}/resume", dependencies=[Depends(require_admin_auth)])
def resume_ai(conversation_id: str, db: Session = Depends(get_db)):
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    conv.status = "ai_active"
    conv.escalation_reason = None
    lead = db.query(Lead).filter(Lead.conversation_id == conversation_id).first()
    if lead:
        lead.requires_human = False
        if lead.lead_status == "handover":
            lead.lead_status = "qualified" if (lead.budget and lead.vehicle_type) else "nurturing"
    db.add(
        AuditLog(
            conversation_id=conversation_id,
            event_type="ai_resumed",
            details={},
        )
    )
    db.commit()
    return {"conversation_id": conversation_id, "status": conv.status}


@app.post("/api/handover/{conversation_id}/reply", dependencies=[Depends(require_admin_auth)])
def human_agent_reply(
    conversation_id: str,
    payload: HumanReplyRequest,
    db: Session = Depends(get_db),
):
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    msg = Message(
        conversation_id=conversation_id,
        role="human_agent",
        content=payload.message,
        model_used=f"human:{payload.agent_name}",
    )
    db.add(msg)
    db.commit()
    return {"status": "sent", "conversation_id": conversation_id, "role": "human_agent"}


@app.get("/api/inventory")
def get_inventory(
    budget: Optional[float] = Query(default=None),
    vehicle_type: Optional[str] = Query(default=None),
    transmission: Optional[str] = Query(default=None),
    fuel_type: Optional[str] = Query(default=None),
    condition: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    if any(v is not None for v in (budget, vehicle_type, transmission, fuel_type, condition)):
        return search_inventory(
            db=db,
            budget=budget,
            vehicle_type=vehicle_type,
            transmission=transmission,
            fuel_type=fuel_type,
            condition=condition,
            limit=30,
        )
    vehicles = db.query(Vehicle).order_by(Vehicle.price.asc()).all()
    return [
        {
            "id": v.id,
            "make": v.make,
            "model": v.model,
            "variant": v.variant,
            "vehicle_type": v.vehicle_type,
            "transmission": v.transmission,
            "fuel_type": v.fuel_type,
            "condition": v.condition,
            "price": v.price,
            "year": v.year,
            "mileage_kmpl": v.mileage_kmpl,
            "in_stock": v.in_stock,
        }
        for v in vehicles
    ]


@app.get("/api/metrics", dependencies=[Depends(require_admin_auth)])
def metrics_endpoint(db: Session = Depends(get_db)):
    return get_system_metrics(db)


@app.post("/api/evaluate", dependencies=[Depends(require_admin_auth)])
def run_evaluation_endpoint(db: Session = Depends(get_db)):
    from evaluation.evaluate import run_evaluation

    report = run_evaluation()
    run_row = EvaluationRun(
        prompt_version=PROMPT_VERSION,
        total_cases=report["total_cases"],
        classification_accuracy=report["classification_accuracy"],
        extraction_f1=report["extraction_f1"],
        escalation_recall=report["escalation_recall"],
        tool_success_rate=report["tool_success_rate"],
        avg_latency_ms=report["avg_latency_ms"],
        cost_savings_percent=report["cost_savings_percent"],
        report=report,
    )
    db.add(run_row)
    db.commit()
    return report


@app.get("/api/evaluate/history", dependencies=[Depends(require_admin_auth)])
def evaluation_history(db: Session = Depends(get_db)):
    runs = db.query(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(10).all()
    return [
        {
            "id": r.id,
            "prompt_version": r.prompt_version,
            "total_cases": r.total_cases,
            "classification_accuracy": r.classification_accuracy,
            "extraction_f1": r.extraction_f1,
            "escalation_recall": r.escalation_recall,
            "cost_savings_percent": r.cost_savings_percent,
            "created_at": r.created_at,
        }
        for r in runs
    ]


@app.post("/api/dealer-gpt", dependencies=[Depends(require_admin_auth)])
def dealer_gpt_endpoint(req: DealerGPTRequest, db: Session = Depends(get_db)):
    try:
        return ask_dealer_gpt(db, req.question)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/test-drives", dependencies=[Depends(require_admin_auth)])
def list_test_drives(db: Session = Depends(get_db)):
    slots = db.query(TestDriveSlot).order_by(TestDriveSlot.date.asc(), TestDriveSlot.id.asc()).limit(25).all()
    return [
        {
            "id": s.id,
            "dealership_id": s.dealership_id,
            "date": s.date,
            "time_slot": s.time_slot,
            "is_booked": s.is_booked,
            "booking_status": s.booking_status,
            "customer_id": s.customer_id,
            "vehicle_id": s.vehicle_id,
        }
        for s in slots
    ]


@app.post("/api/test-drives/book", dependencies=[Depends(require_admin_auth)])
def book_test_drive_endpoint(req: TestDriveBookRequest, db: Session = Depends(get_db)):
    try:
        return request_test_drive_booking(
            db=db,
            slot_id=req.slot_id,
            customer_id=req.customer_id,
            vehicle_id=req.vehicle_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/test-drives/{slot_id}/approve", dependencies=[Depends(require_admin_auth)])
def approve_test_drive_endpoint(slot_id: int, db: Session = Depends(get_db)):
    try:
        return approve_test_drive_booking(db=db, slot_id=slot_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


def _run_async_chat_job(job_id: str, req: ChatRequest):
    db = SessionLocal()
    try:
        result = process_chat_message(db, req)
        ASYNC_JOBS[job_id] = {"status": "completed", "result": result.model_dump()}
    except Exception:
        logger.exception("Async chat job %s failed", job_id)
        ASYNC_JOBS[job_id] = {
            "status": "failed",
            "error": "Failed to process chat job. Please try again.",
        }
    finally:
        db.close()


@app.post("/api/chat/async")
def async_chat_endpoint(req: ChatRequest, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())
    ASYNC_JOBS[job_id] = {"status": "queued", "result": None}
    background_tasks.add_task(_run_async_chat_job, job_id, req)
    return {"job_id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_admin_auth)])
def get_job_status(job_id: str):
    job = ASYNC_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job_id": job_id, **job}


@app.get("/api/webhooks/whatsapp")
def verify_whatsapp_webhook(
    hub_mode: Optional[str] = Query(default=None, alias="hub.mode"),
    hub_challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
    hub_verify_token: Optional[str] = Query(default=None, alias="hub.verify_token"),
):
    expected = settings.whatsapp_verify_token
    if (
        hub_mode == "subscribe"
        and hub_challenge
        and expected
        and hub_verify_token
        and hmac.compare_digest(hub_verify_token.encode("utf-8"), expected.encode("utf-8"))
    ):
        return PlainTextResponse(content=hub_challenge, status_code=200)
    raise HTTPException(status_code=403, detail="Invalid webhook verification token.")


@app.post("/api/webhooks/whatsapp")
async def whatsapp_webhook_endpoint(
    request: Request,
    x_hub_signature_256: Optional[str] = Header(default=None, alias="X-Hub-Signature-256"),
    db: Session = Depends(get_db),
):
    raw_body = await request.body()
    verify_whatsapp_signature(raw_body, x_hub_signature_256)

    payload = await request.json()
    processed: list[dict[str, Any]] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                sender = msg.get("from", "wa_unknown")
                msg_id = msg.get("id")
                body = msg.get("text", {}).get("body", "")
                if not body:
                    continue
                chat_req = ChatRequest(
                    conversation_id=f"wa_{sender}",
                    customer_id=sender,
                    message=body,
                    idempotency_key=msg_id,
                )
                resp = process_chat_message(db, chat_req)
                processed.append(resp.model_dump())
    return {"status": "ok", "processed_count": len(processed), "responses": processed}
