-- =====================================================================
-- Shaliach AI — Phase 1 Non-Destructive Schema Migration (UP)
-- Adds lead research, explainable 0-100 scoring, phone/WhatsApp fields,
-- and allows leads without public email addresses.
-- Safe to run multiple times (idempotent).
-- =====================================================================

BEGIN;

-- 1. Allow preserving high-ticket businesses that only list phone/WhatsApp
ALTER TABLE leads ALTER COLUMN email DROP NOT NULL;

-- 2. Add Phase 1 discovery, research, and scoring columns
ALTER TABLE leads ADD COLUMN IF NOT EXISTS phone VARCHAR;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS whatsapp_number VARCHAR;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS address TEXT;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS lead_score INTEGER;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS priority VARCHAR;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS website_status VARCHAR;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS research_summary JSONB;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS score_breakdown JSONB;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS researched_at TIMESTAMPTZ;

-- 3. Add performance & deduplication indexes
CREATE INDEX IF NOT EXISTS ix_leads_lead_score ON leads (lead_score);
CREATE INDEX IF NOT EXISTS ix_leads_priority ON leads (priority);
CREATE INDEX IF NOT EXISTS ix_leads_whatsapp_number ON leads (whatsapp_number);
CREATE INDEX IF NOT EXISTS ix_leads_phone ON leads (phone);
CREATE INDEX IF NOT EXISTS ix_leads_normalized_email ON leads (normalized_email);
CREATE INDEX IF NOT EXISTS ix_leads_website ON leads (website);

COMMIT;
