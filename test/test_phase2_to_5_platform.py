"""
Shaliach AI — Phases 2-5 Automated Unit & Contract Tests
Runs with stdlib unittest inside the existing API container:
  python -m unittest discover -s /app/test -v
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock

ROOT = Path(__file__).resolve().parents[1]
if (ROOT / "apps" / "api" / "app").exists():
    API_DIR = ROOT / "apps" / "api"
elif (ROOT / "app").exists():
    API_DIR = ROOT
else:
    API_DIR = Path("/app")

if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.enums import AssigneeType, CallStatus, ChannelType, CrmStatus, FollowUpStatus, ValidationStatus
from app.services.ai_sales_agent import detect_escalation_triggers, validate_pricing_guardrails
from app.services.calling_service import create_livekit_access_token, evaluate_calling_eligibility
from app.services.follow_up_service import FollowUpService
from app.services.inbound_parser import html_to_clean_text, looks_like_html, parse_inbound_email
from app.services.whatsapp_service import clean_mime_type, is_within_24h_window, normalize_wa_phone, verify_meta_signature


class TestAISalesAgentAndGuardrails(unittest.TestCase):
    def setUp(self):
        self.kb = [
            {
                "category": "SERVICE",
                "title": "Conversion Website & Booking Portal",
                "content": "Mobile redesign + booking",
                "standardPrice": 1800,
                "minPrice": 1200,
                "maxDiscountPct": 15,
                "isActive": True,
            }
        ]

    def test_pricing_guardrail_blocks_below_min_price_and_excess_discount(self):
        bad_price = "We can build the entire site for $600 today."
        res1 = validate_pricing_guardrails(bad_price, self.kb)
        self.assertTrue(res1["blocked"])
        self.assertFalse(res1["valid"])

        bad_discount = "I can give you 35% discount on this package."
        res2 = validate_pricing_guardrails(bad_discount, self.kb)
        self.assertTrue(res2["blocked"])

        valid_reply = "Our Conversion Website & Booking Portal typically starts at $1,800."
        res3 = validate_pricing_guardrails(valid_reply, self.kb)
        self.assertFalse(res3["blocked"])
        self.assertTrue(res3["valid"])

    def test_escalation_triggers_for_payment_human_legal_and_custom(self):
        esc1 = detect_escalation_triggers("Can I speak to Joshua directly? Ready to pay now.")
        self.assertTrue(esc1["needsEscalation"])
        self.assertIn("HUMAN_REQUESTED", esc1["reasons"])
        self.assertIn("READY_TO_PAY", esc1["reasons"])

        esc2 = detect_escalation_triggers("Please send your NDA and IP ownership contract.")
        self.assertTrue(esc2["needsEscalation"])
        self.assertIn("LEGAL_OR_CONTRACT_QUESTION", esc2["reasons"])

        esc3 = detect_escalation_triggers("Yes, tell me more about booking tables.", classification="INTERESTED", confidence=0.9)
        self.assertFalse(esc3["needsEscalation"])

        # Standard pricing question should NOT silence the AI when SalesKnowledge can answer it
        esc4 = detect_escalation_triggers("How much is a website?", classification="PRICING_REQUEST", confidence=0.88)
        self.assertFalse(esc4["needsEscalation"])

        # Asking how to make payments MUST escalate to Joshua
        esc5 = detect_escalation_triggers("I don't know but how do I make payments", classification="PRICING_REQUEST", confidence=0.9)
        self.assertTrue(esc5["needsEscalation"])
        self.assertIn("READY_TO_PAY", esc5["reasons"])

    def test_clean_mime_type_strips_codec_params(self):
        self.assertEqual(clean_mime_type("audio/ogg;codecs=opus"), "audio/ogg")
        self.assertEqual(clean_mime_type("audio/webm; codecs=opus"), "audio/webm")

    def test_html_email_converted_to_clean_text(self):
        raw_html = "<html><head><style>.a{color:red;}</style></head><body><p>Hello Joshua,</p><p>We&nbsp;want a website &amp; portal.</p></body></html>"
        self.assertTrue(looks_like_html(raw_html))
        cleaned = html_to_clean_text(raw_html)
        self.assertIn("Hello Joshua,", cleaned)
        self.assertIn("We want a website & portal.", cleaned)
        self.assertNotIn("<p>", cleaned)
        self.assertNotIn("color:red", cleaned)

        parsed = parse_inbound_email({"from": "Owner <owner@biz.com>", "subject": "Hi", "html": raw_html})
        self.assertNotIn("<html>", parsed["text"])
        self.assertIn("Hello Joshua,", parsed["text"])

    def test_whatsapp_outreach_opt_out_keywords(self):
        from app.services.whatsapp_service import OPT_OUT_KEYWORDS
        self.assertIn("stop messages", OPT_OUT_KEYWORDS)
        self.assertIn("stop promotions", OPT_OUT_KEYWORDS)
        self.assertIn("not interested", OPT_OUT_KEYWORDS)

    def test_whatsapp_anti_ban_safety_gates_and_template_builder(self):
        worker_dir = ROOT / "apps" / "worker"
        if not (worker_dir / "worker").exists():
            self.skipTest("Worker source directory not mounted in API test container")
        if str(worker_dir) not in sys.path:
            sys.path.insert(0, str(worker_dir))
        from worker.tasks.whatsapp_outreach import (
            build_template_components,
            evaluate_wa_safety_gate,
            is_within_wa_sending_window,
        )

        # Safety gate allows healthy green sends
        ok, reason = evaluate_wa_safety_gate(0, 12, 0, 4, False, "GREEN", 0)
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")

        # Blocks on YELLOW/RED quality rating
        ok_q, reason_q = evaluate_wa_safety_gate(0, 12, 0, 4, False, "YELLOW", 0)
        self.assertFalse(ok_q)
        self.assertIn("quality_not_green", reason_q)

        # Blocks on daily cap, batch rest, cooldown, and 3 consecutive errors
        self.assertFalse(evaluate_wa_safety_gate(12, 12, 0, 4, False, "GREEN", 0)[0])
        self.assertFalse(evaluate_wa_safety_gate(4, 12, 4, 4, False, "GREEN", 0)[0])
        self.assertFalse(evaluate_wa_safety_gate(4, 12, 0, 4, True, "GREEN", 0)[0])
        self.assertFalse(evaluate_wa_safety_gate(0, 12, 0, 4, False, "GREEN", 3)[0])

        # Business hours window (Mon 10:00 UTC allowed, Sat 10:00 UTC blocked, Mon 22:00 UTC blocked)
        self.assertTrue(is_within_wa_sending_window(datetime(2027, 1, 4, 10, 0, tzinfo=timezone.utc)))
        self.assertFalse(is_within_wa_sending_window(datetime(2027, 1, 2, 10, 0, tzinfo=timezone.utc)))
        self.assertFalse(is_within_wa_sending_window(datetime(2027, 1, 4, 22, 0, tzinfo=timezone.utc)))

        # Numbered template {{1}}
        comps_num, prev_num = build_template_components(
            {"components": [{"type": "BODY", "text": "Hi, just curious — are you the owner of {{1}} by any chance?"}]},
            "Nok Bistro",
        )
        self.assertEqual(comps_num[0]["parameters"][0]["text"], "Nok Bistro")
        self.assertIn("Nok Bistro", prev_num)

        # Named template {{business_name}}
        comps_named, prev_named = build_template_components(
            {"components": [{"type": "BODY", "text": "Hi, just curious — are you the owner of {{business_name}} by any chance?"}]},
            "Lagos Grill",
        )
        self.assertEqual(comps_named[0]["parameters"][0]["parameter_name"], "business_name")
        self.assertIn("Lagos Grill", prev_named)


class TestWhatsAppAndCallingEligibility(unittest.TestCase):
    def test_meta_hmac_signature_and_phone_normalization(self):
        import hashlib, hmac
        secret = "test_app_secret_123"
        raw_body = b'{"object":"whatsapp_business_account","entry":[]}'
        sig = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()

        self.assertTrue(verify_meta_signature(secret, raw_body, sig))
        self.assertFalse(verify_meta_signature(secret, raw_body, "sha256=invalidhex"))
        self.assertFalse(verify_meta_signature(secret, raw_body, None))
        self.assertEqual(normalize_wa_phone("+234 801-234-5678"), "2348012345678")

    def test_24h_customer_service_window(self):
        now = datetime.now(timezone.utc)
        self.assertTrue(is_within_24h_window(now + timedelta(hours=2), now=now))
        self.assertFalse(is_within_24h_window(now - timedelta(minutes=1), now=now))
        self.assertFalse(is_within_24h_window(None, now=now))

    def test_calling_eligibility_enforces_country_and_coexistence_rules(self):
        # Nigeria (+234): incoming allowed on Cloud-API-only, outbound blocked by Meta
        ng_res = evaluate_calling_eligibility(
            phone_number_id="12345",
            access_token="token",
            coexistence_mode=False,
            calling_enabled=True,
            country_code="NG",
            business_number="+2348012345678",
        )
        self.assertTrue(ng_res["inboundSupported"])
        self.assertFalse(ng_res["outboundSupported"])
        self.assertFalse(ng_res["videoSupported"])

        # UK (+44): both incoming and outgoing allowed on Cloud-API-only
        uk_res = evaluate_calling_eligibility(
            phone_number_id="12345",
            access_token="token",
            coexistence_mode=False,
            calling_enabled=True,
            country_code="GB",
            business_number="+447700900123",
        )
        self.assertTrue(uk_res["inboundSupported"])
        self.assertTrue(uk_res["outboundSupported"])

        # Coexistence ON: Cloud API calling disabled
        coex_res = evaluate_calling_eligibility(
            phone_number_id="12345",
            access_token="token",
            coexistence_mode=True,
            calling_enabled=True,
            country_code="GB",
            business_number="+447700900123",
        )
        self.assertFalse(coex_res["inboundSupported"])
        self.assertFalse(coex_res["outboundSupported"])

    def test_livekit_jwt_generation(self):
        token = create_livekit_access_token("devkey", "secret123456", "wa-call-test", "joshua")
        parts = token.split(".")
        self.assertEqual(len(parts), 3)


class TestFollowUpCancellationGuards(unittest.IsolatedAsyncioTestCase):
    async def test_follow_up_stops_on_human_takeover_or_suppression(self):
        mock_db = MagicMock()
        mock_task = MagicMock(lead_id="lead-1", conversation_id="conv-1")

        # Lead exists, not suppressed, no reply yet, but Conversation assigned to HUMAN
        mock_lead = MagicMock(
            validation_status=ValidationStatus.VALID.value,
            crm_status=CrmStatus.CONTACTED.value,
            normalized_email="owner@restaurant.ng",
            last_reply_at=None,
            last_contacted_at=datetime.now(timezone.utc) - timedelta(days=3),
        )
        mock_conv = MagicMock(assigned_to=AssigneeType.HUMAN.value, ai_enabled=False)

        r_lead = MagicMock(); r_lead.scalar_one_or_none.return_value = mock_lead
        r_supp = MagicMock(); r_supp.scalar_one_or_none.return_value = None
        r_conv = MagicMock(); r_conv.scalar_one_or_none.return_value = mock_conv
        mock_db.execute = AsyncMock(side_effect=[r_lead, r_supp, r_conv])

        svc = FollowUpService(mock_db)
        eligible, cancel_status, _ = await svc.check_task_eligibility(mock_task)
        self.assertFalse(eligible)
        self.assertEqual(cancel_status, FollowUpStatus.PAUSED_HUMAN.value)


class TestPhase2To5MigrationsAndEnums(unittest.TestCase):
    def test_migrations_and_enums(self):
        self.assertEqual(ChannelType.WHATSAPP.value, "WHATSAPP")
        self.assertEqual(CallStatus.PRE_ACCEPTED.value, "PRE_ACCEPTED")
        mig_dir = ROOT / "infrastructure" / "migrations"
        if mig_dir.exists():
            up_sql = (mig_dir / "002_phase2_to_5_up.sql").read_text(encoding="utf-8")
            down_sql = (mig_dir / "002_phase2_to_5_down.sql").read_text(encoding="utf-8")
            for tbl in ("whatsapp_messages", "sales_knowledge", "channel_consents", "follow_up_tasks", "call_records"):
                self.assertIn(f"CREATE TABLE IF NOT EXISTS {tbl}", up_sql)
                self.assertIn(f"DROP TABLE IF EXISTS {tbl}", down_sql)


if __name__ == "__main__":
    unittest.main()
