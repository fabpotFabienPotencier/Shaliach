-- Shaliach AI — Phases 2 to 5 Non-Destructive Schema Migration (UP)
-- Adds WhatsApp Cloud API messages, Sales Knowledge base, Channel Consents,
-- Multi-channel Follow-Up tasks, Voice Call records, and Conversation extensions.

ALTER TABLE conversations
  ADD COLUMN IF NOT EXISTS channel VARCHAR NOT NULL DEFAULT 'EMAIL',
  ADD COLUMN IF NOT EXISTS assigned_to VARCHAR NOT NULL DEFAULT 'AI',
  ADD COLUMN IF NOT EXISTS ai_enabled BOOLEAN NOT NULL DEFAULT TRUE,
  ADD COLUMN IF NOT EXISTS ai_paused_reason TEXT,
  ADD COLUMN IF NOT EXISTS unread_count INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS wa_window_expires_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS external_thread_id VARCHAR;

CREATE INDEX IF NOT EXISTS ix_conversations_channel ON conversations (channel);
CREATE INDEX IF NOT EXISTS ix_conversations_assigned_to ON conversations (assigned_to);
CREATE INDEX IF NOT EXISTS ix_conversations_external_thread_id ON conversations (external_thread_id);

CREATE TABLE IF NOT EXISTS whatsapp_messages (
  id VARCHAR PRIMARY KEY,
  conversation_id VARCHAR NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  lead_id VARCHAR NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
  wa_message_id VARCHAR UNIQUE,
  direction VARCHAR NOT NULL DEFAULT 'INBOUND',
  message_type VARCHAR NOT NULL DEFAULT 'text',
  from_number VARCHAR,
  to_number VARCHAR,
  text_body TEXT,
  media_id VARCHAR,
  media_r2_key VARCHAR,
  media_url TEXT,
  media_mime_type VARCHAR,
  media_filename VARCHAR,
  interactive_payload JSONB,
  template_name VARCHAR,
  status VARCHAR NOT NULL DEFAULT 'RECEIVED',
  error_code VARCHAR,
  error_message TEXT,
  sent_by VARCHAR NOT NULL DEFAULT 'LEAD',
  reply_to_wa_message_id VARCHAR,
  classification VARCHAR,
  status_updated_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_whatsapp_messages_conversation_id ON whatsapp_messages (conversation_id);
CREATE INDEX IF NOT EXISTS ix_whatsapp_messages_lead_id ON whatsapp_messages (lead_id);
CREATE INDEX IF NOT EXISTS ix_whatsapp_messages_created_at ON whatsapp_messages (created_at);

CREATE TABLE IF NOT EXISTS sales_knowledge (
  id VARCHAR PRIMARY KEY,
  category VARCHAR NOT NULL DEFAULT 'SERVICE',
  title VARCHAR NOT NULL,
  content TEXT NOT NULL,
  currency VARCHAR NOT NULL DEFAULT 'NGN',
  standard_price DOUBLE PRECISION,
  min_price DOUBLE PRECISION,
  max_discount_pct DOUBLE PRECISION DEFAULT 0,
  delivery_timeline VARCHAR,
  requires_manual_approval BOOLEAN NOT NULL DEFAULT FALSE,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_sales_knowledge_category ON sales_knowledge (category);
CREATE INDEX IF NOT EXISTS ix_sales_knowledge_is_active ON sales_knowledge (is_active);

CREATE TABLE IF NOT EXISTS channel_consents (
  id VARCHAR PRIMARY KEY,
  lead_id VARCHAR NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
  channel VARCHAR NOT NULL,
  consent_status VARCHAR NOT NULL DEFAULT 'UNKNOWN',
  opt_in_source VARCHAR,
  opt_in_note TEXT,
  call_permission_status VARCHAR DEFAULT 'NONE',
  permission_requested_at TIMESTAMPTZ,
  permission_expires_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_channel_consents_lead_channel ON channel_consents (lead_id, channel);
CREATE INDEX IF NOT EXISTS ix_channel_consents_consent_status ON channel_consents (consent_status);

CREATE TABLE IF NOT EXISTS follow_up_tasks (
  id VARCHAR PRIMARY KEY,
  lead_id VARCHAR NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
  conversation_id VARCHAR REFERENCES conversations(id) ON DELETE SET NULL,
  channel VARCHAR NOT NULL DEFAULT 'EMAIL',
  attempt_number INTEGER NOT NULL DEFAULT 1,
  scheduled_at TIMESTAMPTZ NOT NULL,
  status VARCHAR NOT NULL DEFAULT 'PENDING',
  subject_hint VARCHAR,
  message_preview TEXT,
  outcome TEXT,
  sent_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_follow_up_tasks_lead_id ON follow_up_tasks (lead_id);
CREATE INDEX IF NOT EXISTS ix_follow_up_tasks_status_scheduled_at ON follow_up_tasks (status, scheduled_at);

CREATE TABLE IF NOT EXISTS call_records (
  id VARCHAR PRIMARY KEY,
  lead_id VARCHAR REFERENCES leads(id) ON DELETE SET NULL,
  conversation_id VARCHAR REFERENCES conversations(id) ON DELETE SET NULL,
  meta_call_id VARCHAR UNIQUE,
  phone_number_id VARCHAR,
  from_number VARCHAR,
  to_number VARCHAR,
  direction VARCHAR NOT NULL DEFAULT 'INBOUND',
  status VARCHAR NOT NULL DEFAULT 'RINGING',
  handler_type VARCHAR NOT NULL DEFAULT 'HUMAN',
  duration_seconds INTEGER,
  recording_r2_key VARCHAR,
  transcript TEXT,
  ai_summary TEXT,
  operator_notes TEXT,
  sdp_offer TEXT,
  sdp_answer TEXT,
  livekit_room_name VARCHAR,
  failure_reason TEXT,
  started_at TIMESTAMPTZ,
  answered_at TIMESTAMPTZ,
  ended_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_call_records_lead_id ON call_records (lead_id);
CREATE INDEX IF NOT EXISTS ix_call_records_status ON call_records (status);
CREATE INDEX IF NOT EXISTS ix_call_records_created_at ON call_records (created_at);
