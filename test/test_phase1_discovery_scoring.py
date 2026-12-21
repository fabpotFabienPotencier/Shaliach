"""
Shaliach AI — Phase 1 Automated Unit & Contract Tests
Covers:
  1. Location parsing (Nigerian districts + International markets)
  2. Live HTML website audit & WhatsApp link extraction
  3. Explainable 0-100 scoring rubric (30/25/25/20 weights, evidence-only commercial scoring, suppression & eligibility)
  4. Configurable targeting defaults & curiosity-first outreach templates
  5. SQL migration & rollback file presence and idempotency checks
"""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "apps" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.enums import CrmStatus, LeadPriority
from app.services.lead_research import (
    DEFAULT_FOLLOWUP_TEMPLATE,
    DEFAULT_OPENING_TEMPLATE,
    DEFAULT_TARGET_CATEGORIES,
    DEFAULT_TARGET_MARKETS,
    inspect_html_signals,
    parse_location_parts,
    score_business_lead,
)


def test_parse_nigerian_and_international_locations():
    vi = parse_location_parts("Victoria Island, Lagos, Nigeria")
    assert vi["city"] == "Victoria Island, Lagos"
    assert vi["state"] == "Lagos"
    assert vi["country"] == "Nigeria"

    abj = parse_location_parts("Maitama, Abuja, Nigeria")
    assert abj["city"] == "Maitama, Abuja"
    assert abj["country"] == "Nigeria"

    ph = parse_location_parts("Old GRA, Port Harcourt, Nigeria")
    assert ph["country"] == "Nigeria"

    us = parse_location_parts("Austin, TX")
    assert us["city"] == "Austin"
    assert us["state"] == "TX"
    assert us["country"] == "United States"

    dubai = parse_location_parts("Downtown Dubai, Dubai, United Arab Emirates")
    assert dubai["country"] == "United Arab Emirates"


def test_html_audit_detects_missing_conversion_signals():
    outdated_html = """
    <html>
      <head><title></title></head>
      <body>
        <h2>Welcome to Lagos Bistro</h2>
        <p>Call us to book a table.</p>
      </body>
    </html>
    """
    res = inspect_html_signals(
        html_text=outdated_html,
        final_url="http://lagosbistro.example",
        load_time_ms=3200,
        status_code=200,
    )
    assert res["websiteReachable"] is True
    assert res["isHttps"] is False
    assert res["hasMobileViewport"] is False
    assert res["hasBooking"] is False
    assert res["hasEnquiryForm"] is False
    assert res["hasPayment"] is False
    assert res["loadTimeMs"] == 3200
    assert len(res["opportunitiesDetected"]) >= 5


def test_html_audit_detects_modern_features_and_whatsapp():
    modern_html = """
    <html>
      <head>
        <meta name="viewport" content="width=device-width, initial-scale=1.0" />
        <meta name="description" content="Premier private dental clinic in Ikoyi." />
        <title>Ikoyi Dental Clinic</title>
      </head>
      <body>
        <h1>Ikoyi Dental Clinic</h1>
        <a href="https://calendly.com/ikoyidental/consult">Book Appointment</a>
        <a href="https://wa.me/2348012345678">Chat on WhatsApp</a>
        <form action="/contact"><input name="email" /><input name="message" /></form>
        <script src="https://js.paystack.co/v1/inline.js"></script>
      </body>
    </html>
    """
    res = inspect_html_signals(
        html_text=modern_html,
        final_url="https://ikoyidental.ng",
        load_time_ms=420,
        status_code=200,
    )
    assert res["websiteReachable"] is True
    assert res["isHttps"] is True
    assert res["hasMobileViewport"] is True
    assert res["hasBooking"] is True
    assert res["hasPayment"] is True
    assert res["hasEnquiryForm"] is True
    assert res["hasWhatsAppLink"] is True
    assert res["extractedWhatsApp"] == "2348012345678"
    assert res["seoBasics"]["hasTitle"] is True
    assert res["seoBasics"]["hasMetaDescription"] is True


def test_scoring_rubric_high_priority_restaurant_with_digital_gaps():
    research = inspect_html_signals(
        html_text="<html><body><p>Welcome</p></body></html>",
        final_url="http://ikoyigrill.ng",
        load_time_ms=2800,
        status_code=200,
    )
    scored = score_business_lead(
        lead_data={
            "business_name": "Ikoyi Grill",
            "website": "http://ikoyigrill.ng",
            "email": "bookings@ikoyigrill.ng",
            "phone": "+2348099990000",
            "address": "14 Bourdillon Road, Ikoyi",
            "city": "Ikoyi, Lagos",
            "category": "Restaurants and premium dining",
        },
        research=research,
        is_suppressed=False,
    )
    assert 70 <= scored["totalScore"] <= 100
    assert scored["priority"] == LeadPriority.HIGH.value
    assert scored["breakdown"]["digitalOpportunity"]["score"] <= 30
    assert scored["breakdown"]["businessFit"]["score"] == 25
    assert scored["breakdown"]["commercialPotential"]["score"] <= 25
    assert scored["breakdown"]["contactability"]["score"] == 16  # email (10) + phone (6)
    assert len(scored["reasons"]) >= 4


def test_wealthy_district_alone_does_not_inflate_commercial_potential():
    no_web_research = {
        "websiteReachable": False,
        "hasEnquiryForm": False,
        "opportunitiesDetected": ["No website"],
    }
    scored = score_business_lead(
        lead_data={
            "business_name": "Unnamed Lounge",
            "website": "",
            "email": "",
            "phone": "",
            "address": "",
            "city": "Banana Island, Lagos",
            "category": "Lounges and entertainment venues",
        },
        research=no_web_research,
        is_suppressed=False,
    )
    assert scored["breakdown"]["commercialPotential"]["score"] == 0
    assert scored["priority"] == LeadPriority.NOT_ELIGIBLE.value


def test_suppressed_lead_always_not_eligible_and_zero_score():
    research = inspect_html_signals(
        html_text="<html><body><form><input name='email'/></form></body></html>",
        final_url="https://examplehotel.com",
        load_time_ms=300,
        status_code=200,
    )
    scored = score_business_lead(
        lead_data={
            "business_name": "Example Hotel",
            "website": "https://examplehotel.com",
            "email": "gm@examplehotel.com",
            "category": "Hotels and hospitality",
        },
        research=research,
        is_suppressed=True,
    )
    assert scored["priority"] == LeadPriority.NOT_ELIGIBLE.value
    assert scored["totalScore"] == 0


def test_default_markets_categories_and_templates():
    labels = " | ".join(m["label"] for m in DEFAULT_TARGET_MARKETS)
    for required_place in [
        "Victoria Island",
        "Ikoyi",
        "Lekki Phase 1",
        "Banana Island",
        "Ikeja GRA",
        "Oniru",
        "Eko Atlantic",
        "Maitama",
        "Asokoro",
        "Wuse 2",
        "Guzape",
        "Jabi",
        "Old GRA",
        "Peter Odili Road",
        "Trans Amadi",
        "Enugu GRA",
        "United States",
        "United Kingdom",
        "United Arab Emirates",
        "Canada",
        "Australia",
    ]:
        assert required_place in labels

    cats_joined = " | ".join(DEFAULT_TARGET_CATEGORIES).lower()
    for required_cat in [
        "restaurant",
        "hotel",
        "real estate",
        "private clinic",
        "lounge",
        "event",
        "luxury retail",
        "car dealership",
        "construction",
    ]:
        assert required_cat in cats_joined

    rendered_open = DEFAULT_OPENING_TEMPLATE.format(business_name="Nok by Alara")
    assert "Nok by Alara" in rendered_open
    rendered_follow = DEFAULT_FOLLOWUP_TEMPLATE.format(
        business_name="Nok by Alara",
        opportunity_hint="no online table reservation flow",
    )
    assert "no online table reservation flow" in rendered_follow


def test_phase1_migrations_and_enums_exist():
    up_sql = (ROOT / "infrastructure" / "migrations" / "001_phase1_up.sql").read_text(encoding="utf-8")
    down_sql = (ROOT / "infrastructure" / "migrations" / "001_phase1_down.sql").read_text(encoding="utf-8")

    assert "ALTER TABLE leads ALTER COLUMN email DROP NOT NULL" in up_sql
    assert "ADD COLUMN IF NOT EXISTS lead_score INTEGER" in up_sql
    assert "ADD COLUMN IF NOT EXISTS research_summary JSONB" in up_sql
    assert "DROP COLUMN IF EXISTS lead_score" in down_sql
    assert "DROP COLUMN IF EXISTS research_summary" in down_sql

    assert CrmStatus.RESEARCHED.value == "RESEARCHED"
    assert CrmStatus.QUALIFIED.value == "QUALIFIED"
    assert CrmStatus.OUTREACH_ELIGIBLE.value == "OUTREACH_ELIGIBLE"
