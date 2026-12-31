-- Shaliach AI — Phases 2 to 5 Non-Destructive Rollback (DOWN)

DROP TABLE IF EXISTS call_records;
DROP TABLE IF EXISTS follow_up_tasks;
DROP TABLE IF EXISTS channel_consents;
DROP TABLE IF EXISTS sales_knowledge;
DROP TABLE IF EXISTS whatsapp_messages;

ALTER TABLE conversations
  DROP COLUMN IF EXISTS external_thread_id,
  DROP COLUMN IF EXISTS wa_window_expires_at,
  DROP COLUMN IF EXISTS unread_count,
  DROP COLUMN IF EXISTS ai_paused_reason,
  DROP COLUMN IF EXISTS ai_enabled,
  DROP COLUMN IF EXISTS assigned_to,
  DROP COLUMN IF EXISTS channel;
