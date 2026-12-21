-- =====================================================================
-- Shaliach AI — Phase 1 Rollback Migration (DOWN)
-- Safely reverts Phase 1 columns and indexes without dropping existing
-- leads that have a valid email address.
-- Note: Any phone-only leads (email IS NULL) added during Phase 1 will
-- be given a placeholder or must be exported before restoring NOT NULL.
-- =====================================================================

BEGIN;

-- 1. Drop Phase 1 indexes
DROP INDEX IF EXISTS ix_leads_lead_score;
DROP INDEX IF EXISTS ix_leads_priority;
DROP INDEX IF EXISTS ix_leads_whatsapp_number;
DROP INDEX IF EXISTS ix_leads_phone;
DROP INDEX IF EXISTS ix_leads_normalized_email;
DROP INDEX IF EXISTS ix_leads_website;

-- 2. Drop Phase 1 columns
ALTER TABLE leads DROP COLUMN IF EXISTS researched_at;
ALTER TABLE leads DROP COLUMN IF EXISTS score_breakdown;
ALTER TABLE leads DROP COLUMN IF EXISTS research_summary;
ALTER TABLE leads DROP COLUMN IF EXISTS website_status;
ALTER TABLE leads DROP COLUMN IF EXISTS priority;
ALTER TABLE leads DROP COLUMN IF EXISTS lead_score;
ALTER TABLE leads DROP COLUMN IF EXISTS address;
ALTER TABLE leads DROP COLUMN IF EXISTS whatsapp_number;
ALTER TABLE leads DROP COLUMN IF EXISTS phone;

-- 3. Restore NOT NULL on email only if no NULL rows exist
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM leads WHERE email IS NULL) THEN
        ALTER TABLE leads ALTER COLUMN email SET NOT NULL;
    END IF;
END $$;

-- 4. Clean up Phase 1 targeting settings keys (optional)
DELETE FROM settings WHERE key IN (
    'discovery_target_markets',
    'discovery_target_categories',
    'discovery_daily_target',
    'outreach_opening_template',
    'outreach_followup_template'
);

COMMIT;
