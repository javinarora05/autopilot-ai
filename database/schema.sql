-- PostgreSQL Schema for AutoPilot AI

CREATE TABLE IF NOT EXISTS vehicles (
    id SERIAL PRIMARY KEY,
    make VARCHAR(64) NOT NULL,
    model VARCHAR(64) NOT NULL,
    variant VARCHAR(64) NOT NULL,
    vehicle_type VARCHAR(32) NOT NULL,
    transmission VARCHAR(32) NOT NULL,
    fuel_type VARCHAR(32) NOT NULL,
    condition VARCHAR(16) NOT NULL,
    price DOUBLE PRECISION NOT NULL,
    year INTEGER NOT NULL DEFAULT 2026,
    mileage_kmpl DOUBLE PRECISION,
    in_stock BOOLEAN NOT NULL DEFAULT TRUE,
    dealership_id INTEGER NOT NULL DEFAULT 101
);

CREATE TABLE IF NOT EXISTS conversations (
    id VARCHAR(64) PRIMARY KEY,
    customer_id VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'ai_active',
    escalation_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS messages (
    id SERIAL PRIMARY KEY,
    conversation_id VARCHAR(64) NOT NULL REFERENCES conversations(id),
    idempotency_key VARCHAR(128),
    role VARCHAR(32) NOT NULL,
    content TEXT NOT NULL,
    intent VARCHAR(64),
    confidence DOUBLE PRECISION,
    model_used VARCHAR(64),
    prompt_version VARCHAR(32) DEFAULT 'v1.0',
    tokens_input INTEGER DEFAULT 0,
    tokens_output INTEGER DEFAULT 0,
    latency_ms DOUBLE PRECISION DEFAULT 0.0,
    estimated_cost_usd DOUBLE PRECISION DEFAULT 0.0,
    execution_trace JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (conversation_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS leads (
    id SERIAL PRIMARY KEY,
    conversation_id VARCHAR(64) UNIQUE NOT NULL REFERENCES conversations(id),
    customer_id VARCHAR(64) NOT NULL,
    customer_name VARCHAR(128),
    budget DOUBLE PRECISION,
    vehicle_type VARCHAR(32),
    transmission VARCHAR(32),
    fuel_type VARCHAR(32),
    condition VARCHAR(16),
    down_payment DOUBLE PRECISION,
    purchase_timeline VARCHAR(64),
    intent VARCHAR(64),
    intent_level VARCHAR(16) NOT NULL DEFAULT 'unknown',
    lead_status VARCHAR(32) NOT NULL DEFAULT 'new',
    missing_fields JSONB DEFAULT '[]'::jsonb,
    requires_human BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS tool_executions (
    id SERIAL PRIMARY KEY,
    conversation_id VARCHAR(64) NOT NULL,
    tool_name VARCHAR(64) NOT NULL,
    arguments JSONB DEFAULT '{}'::jsonb,
    result JSONB DEFAULT '{}'::jsonb,
    success BOOLEAN NOT NULL DEFAULT TRUE,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id SERIAL PRIMARY KEY,
    conversation_id VARCHAR(64) NOT NULL,
    event_type VARCHAR(64) NOT NULL,
    details JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS test_drive_slots (
    id SERIAL PRIMARY KEY,
    dealership_id INTEGER NOT NULL DEFAULT 101,
    date VARCHAR(16) NOT NULL,
    time_slot VARCHAR(32) NOT NULL,
    is_booked BOOLEAN NOT NULL DEFAULT FALSE,
    booking_status VARCHAR(32) NOT NULL DEFAULT 'available',
    customer_id VARCHAR(64),
    vehicle_id INTEGER
);
