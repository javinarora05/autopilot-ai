# AutoPilot AI — Automotive Dealership Sales Agent (Local Prototype)

**AutoPilot AI** is a local prototype of a multilingual (English & Hinglish) automotive dealership sales agent. It demonstrates LangGraph multi-node orchestration, structured lead extraction, deterministic inventory/EMI/test-drive tools, guardrails, human-in-the-loop handover, bounded BI queries (DealerGPT), and an automated evaluation harness.

> **Prototype Notice**: This repository is a local prototype intended for development and demonstration. It uses an in-process background job dictionary (not a distributed queue), SQLite by default locally, and a deterministic local fallback when no LLM API key is configured.

## System Architecture

```mermaid
flowchart TD
    UI["React Dashboard + WhatsApp Simulator"] --> API["FastAPI Gateway (Auth + Scoped Idempotency)"]
    API --> G["LangGraph Agent Workflow"]
    G --> GuardIn["Input Guardrails (Prompt Injection / Discount Policy)"]
    GuardIn -->|Unsafe| Human["Human Handover + Pause AI"]
    GuardIn -->|Safe| Classify["Intent Classifier (Bounded History + Small Model)"]
    Classify --> Extract["Structured Lead Extractor (Pydantic)"]
    Extract --> Qualify["Lead Qualifier & Confidence Check"]
    Qualify -->|Service / Low Confidence| Human
    Qualify -->|Purchase / Financing / Test Drive| Tools["Deterministic Tools (Inventory, EMI, Slots, Policy RAG)"]
    Tools --> Draft["Response Drafter (Model Router: Small vs Strong)"]
    Draft --> GuardOut["Output Validator (Grounding & Price Check)"]
    GuardOut -->|Violation| Human
    GuardOut -->|Valid| DB["PostgreSQL / SQLite Persistence"]
```

## Project Runflow (End-to-End Request Lifecycle)

1. **Incoming Request (`POST /api/chat` in `app/main.py` -> `process_chat_message` in `app/services/conversation.py`)**:
   - Acquires a per-`(conversation_id, idempotency_key)` lock and checks for an existing message with the same key. If found, it immediately returns the paired original assistant response (`duplicate_request: true`).
   - Ensures `Conversation` and `Lead` rows exist, loads the last 6 prior turns (`history[-6:]`), and persists the incoming customer message (catching `IntegrityError` on concurrent races).
   - If `Conversation.status == "human_handover"`, the AI stays paused and returns a human-handover notice without invoking the LLM graph.
2. **LangGraph Execution (`build_agent_graph` in `app/agents/graph.py`)**:
   - `guard_input`: Checks for prompt-injection patterns and discount requests exceeding `MAX_DISCOUNT_PERCENT` (`app/guardrails/validator.py`).
   - `classify` & `extract`: Uses `select_model` (`app/llm/model_router.py`) to route routine classification and structured Pydantic `LeadInfo` extraction to `small_model`, passing bounded `history`.
   - `qualify`: Merges newly extracted fields into `lead_data` without overwriting known values with `null` (`_merge_lead_data`). Routes `service_inquiry`, angry users, or low confidence (`< 0.65`) to `human_handover`.
   - `tools`: Runs deterministic tools (`search_inventory`, `calculate_emi`, `check_test_drive_slots`, `search_dealership_policies`). Any DB tool failure triggers `db.rollback()` so the session stays healthy.
   - `draft` & `validate`: Drafts a grounded reply (routing complex/low-confidence turns to `strong_model`), then verifies that mentioned `₹` prices (`>= 100,000`) and discount claims match tool outputs.
3. **Persistence & Response**:
   - Updates `Lead`, `Conversation`, `ToolExecution`, `AuditLog`, and `Message` (including `execution_trace` and estimated token/cost metrics) and returns `ChatResponse`.

## How Key Mechanisms Work

- **How non-destructive memory works**: `_merge_lead_data` in `app/agents/nodes.py` iterates over newly extracted `LeadInfo` fields and only overwrites a field in `lead_data` when the new value is not `None`, then recomputes `missing_fields` (`budget`, `vehicle_type`, `condition`).
- **How DealerGPT stays read-only**: `ask_dealer_gpt` in `app/services/dealer_gpt.py` never runs model-generated SQL. It matches questions to 6 predefined, parameterized SQLAlchemy ORM queries and returns `supported: false` for anything else.
- **How human handover works**: Escalation sets `Conversation.status = "human_handover"` and `Lead.requires_human = True`. Automated AI replies stay paused until an advisor calls `POST /api/handover/{id}/resume` (or replies manually via `POST /api/handover/{id}/reply`).

## Key Capabilities & Design Choices

1. **Multi-Turn Conversation Memory & Bounded History**:
   - Passes the last 6 prior turns (`history[-6:]`) into classification, extraction, and drafting so follow-up references (e.g. `"Book it for Saturday"` after a test-drive prompt) resolve cleanly.
   - Merges newly extracted lead fields into persisted lead state without overwriting known fields with `null`.
2. **Model Paths (OpenRouter / Gemini / OpenAI vs Local Fallback) & Estimated Costs**:
   - **With `OPENROUTER_API_KEY`, `GEMINI_API_KEY`, or `OPENAI_API_KEY`**: Calls OpenRouter (`https://openrouter.ai/api/v1` via OpenAI-compatible SDK), Gemini (`google-genai`), or OpenAI (`openai`) with structured JSON outputs and `tenacity` retries.
   - **Without API keys (`LLM_PROVIDER=auto` / `mock`)**: Uses a deterministic Hinglish-aware local fallback (`model_used` includes `(local-fallback)`).
   - **Cost Metrics**: Token-based costs (`estimated_cost_usd`) are **estimates** calculated from configured per-1M-token rates and approximate token counts in fallback mode.
3. **API Authentication & WhatsApp Webhook**:
   - **Protected Routes**: CRM reads/writes, handover/resume/reply, test-drive approvals, DealerGPT, metrics, evaluation, and async job status require `Authorization: Bearer <ADMIN_API_TOKEN>` or `X-API-Key: <ADMIN_API_TOKEN>` (compared with `hmac.compare_digest`). Local default: `dev-local-token`.
   - **WhatsApp Simulator vs Webhook**: The React UI includes a local WhatsApp Simulator (`POST /api/chat`). The `/api/webhooks/whatsapp` endpoint verifies `WHATSAPP_VERIFY_TOKEN` on `GET` and validates `X-Hub-Signature-256` (HMAC-SHA256 over the raw body using `WHATSAPP_APP_SECRET`) on `POST`. If `WHATSAPP_APP_SECRET` is not set, `POST /api/webhooks/whatsapp` is disabled (`403`).
4. **DealerGPT (Bounded Parameterized Queries)**:
   - Does **not** execute arbitrary model-generated SQL. Maps supported owner questions to a fixed set of read-only parameterized SQLAlchemy ORM queries and returns a clear unsupported-query message otherwise.
5. **Scoped Concurrent-Safe Idempotency**:
   - Idempotency keys are scoped per `(conversation_id, idempotency_key)` with a per-key lock and `IntegrityError` recovery so concurrent duplicate requests return the original paired response without corrupting the database session.
6. **Evaluation Framework**:
   - `evaluation/evaluate.py` runs `Model Router (Hybrid)`, `Small Model Only`, and `Strong Model Only` **independently** against `evaluation/dataset.jsonl` and reports each strategy's own accuracy, F1, latency, and estimated cost.

## Running Locally

### 1. Backend (FastAPI + LangGraph)
```bash
cd autopilot-ai
python -m venv .venv
.venv\Scripts\activate      # Windows
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
*Create a `.env` file in `autopilot-ai/` (copied from `.env.example`) and set your OpenRouter API key:*
```env
LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=sk-or-v1-your-key-here
SMALL_MODEL=google/gemini-2.0-flash-lite-001
STRONG_MODEL=google/gemini-2.5-flash
ADMIN_API_TOKEN=dev-local-token
```

### 2. Frontend (React + Vite)
```bash
cd autopilot-ai/frontend
npm install
npm run dev
```
Open `http://localhost:5173`. In local development, the frontend sends `VITE_ADMIN_API_TOKEN` (default `dev-local-token`).

### 3. Run Tests & Evaluation Suite
```bash
pytest -v
python -m evaluation.evaluate
```

### 4. Docker Compose (PostgreSQL + AI Service)
```bash
docker compose up --build
```
Starts `postgres` (with `database/schema.sql`) and `ai-service` on port `8000`. Run the React frontend separately via `npm run dev` in `frontend/`.
