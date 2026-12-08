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

## Key Capabilities & Design Choices

1. **Multi-Turn Conversation Memory & Bounded History**:
   - Passes the last 6 prior turns (`history[-6:]`) into classification, extraction, and drafting so follow-up references (e.g. `"Book it for Saturday"` after a test-drive prompt) resolve cleanly.
   - Merges newly extracted lead fields into persisted lead state without overwriting known fields with `null`.
2. **Model Paths (Live LLM vs Local Fallback) & Estimated Costs**:
   - **With `GEMINI_API_KEY` or `OPENAI_API_KEY`**: Calls Gemini (`google-genai`) or OpenAI (`openai`) with structured outputs and `tenacity` retries.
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
*Configure `.env` (from `.env.example`) to set `ADMIN_API_TOKEN`, `GEMINI_API_KEY` / `OPENAI_API_KEY`, or `WHATSAPP_APP_SECRET`.*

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
