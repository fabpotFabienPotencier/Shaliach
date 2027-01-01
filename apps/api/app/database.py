"""
Shaliach AI — Async SQLAlchemy Database Engine.
Replaces packages/database (Prisma).
"""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .config import get_settings


class Base(DeclarativeBase):
    """SQLAlchemy declarative base for all models."""
    pass


settings = get_settings()

engine = create_async_engine(
    settings.async_database_url,
    echo=settings.is_development,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncSession:
    """Dependency: yield an async database session."""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db() -> None:
    """Ensure database tables exist and seed initial data if empty."""
    import logging
    import uuid
    import bcrypt
    from sqlalchemy import select, func, text
    from .models import (
        User,
        SenderProfile,
        Setting,
        WhatsAppMessage,
        SalesKnowledge,
        ChannelConsent,
        FollowUpTask,
        CallRecord,
    )

    logger = logging.getLogger("shaliach.db")

    try:
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
        except Exception as e:
            logger.warning(f"Metadata create_all notice: {e}")

        # Idempotently ensure campaigns & leads table columns exist using autocommit connections
        column_migrations = [
            ("campaigns", "prompt_guidelines", "TEXT"),
            ("campaigns", "template_subject", "VARCHAR"),
            ("campaigns", "template_body_text", "TEXT"),
            ("campaigns", "template_body_html", "TEXT"),
            ("campaigns", "scheduled_at", "TIMESTAMPTZ"),
            ("campaigns", "started_at", "TIMESTAMPTZ"),
            ("campaigns", "completed_at", "TIMESTAMPTZ"),
            ("leads", "normalized_email", "VARCHAR"),
            ("leads", "source", "VARCHAR"),
            ("leads", "phone", "VARCHAR"),
            ("leads", "whatsapp_number", "VARCHAR"),
            ("leads", "address", "TEXT"),
            ("leads", "lead_score", "INTEGER"),
            ("leads", "priority", "VARCHAR"),
            ("leads", "website_status", "VARCHAR"),
            ("leads", "research_summary", "JSONB"),
            ("leads", "score_breakdown", "JSONB"),
            ("leads", "researched_at", "TIMESTAMPTZ"),
            ("leads", "last_reply_at", "TIMESTAMPTZ"),
            ("leads", "expected_revenue", "NUMERIC(12, 2) DEFAULT 0"),
            ("leads", "confirmed_revenue", "NUMERIC(12, 2) DEFAULT 0"),
            ("leads", "follow_up_date", "TIMESTAMPTZ"),
            ("lead_lists", "description", "TEXT"),
            ("inbound_messages", "attachments", "JSON DEFAULT '[]'::json"),
            ("inbound_messages", "quoted_text", "TEXT"),
            ("email_messages", "attachments", "JSON DEFAULT '[]'::json"),
            ("conversations", "channel", "VARCHAR NOT NULL DEFAULT 'EMAIL'"),
            ("conversations", "assigned_to", "VARCHAR NOT NULL DEFAULT 'AI'"),
            ("conversations", "ai_enabled", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ("conversations", "ai_paused_reason", "TEXT"),
            ("conversations", "unread_count", "INTEGER NOT NULL DEFAULT 0"),
            ("conversations", "wa_window_expires_at", "TIMESTAMPTZ"),
            ("conversations", "external_thread_id", "VARCHAR"),
        ]
        for tbl, col, col_type in column_migrations:
            try:
                async with engine.connect() as conn:
                    conn_auto = await conn.execution_options(isolation_level="AUTOCOMMIT")
                    await conn_auto.execute(text(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS {col} {col_type}"))
            except Exception as e:
                logger.warning(f"Column migration {tbl}.{col} skipped: {e}")

        # Phase 1 non-destructive lead enhancements: allow phone/WhatsApp-only leads and add indexes
        phase1_ddl = [
            "ALTER TABLE leads ALTER COLUMN email DROP NOT NULL",
            "CREATE INDEX IF NOT EXISTS ix_leads_lead_score ON leads (lead_score)",
            "CREATE INDEX IF NOT EXISTS ix_leads_priority ON leads (priority)",
            "CREATE INDEX IF NOT EXISTS ix_leads_whatsapp_number ON leads (whatsapp_number)",
            "CREATE INDEX IF NOT EXISTS ix_leads_phone ON leads (phone)",
            "CREATE INDEX IF NOT EXISTS ix_leads_normalized_email ON leads (normalized_email)",
            "CREATE INDEX IF NOT EXISTS ix_leads_website ON leads (website)",
            "CREATE INDEX IF NOT EXISTS ix_conversations_channel ON conversations (channel)",
            "CREATE INDEX IF NOT EXISTS ix_conversations_assigned_to ON conversations (assigned_to)",
            "CREATE INDEX IF NOT EXISTS ix_conversations_external_thread_id ON conversations (external_thread_id)",
        ]
        for stmt_sql in phase1_ddl:
            try:
                async with engine.connect() as conn:
                    conn_auto = await conn.execution_options(isolation_level="AUTOCOMMIT")
                    await conn_auto.execute(text(stmt_sql))
            except Exception as e:
                logger.warning(f"Phase 1 DDL skipped ({stmt_sql[:40]}): {e}")

        # Ensure sender profile reply_to is routed to the root domain where Cloudflare MX records exist
        try:
            async with engine.connect() as conn:
                conn_auto = await conn.execution_options(isolation_level="AUTOCOMMIT")
                await conn_auto.execute(text("UPDATE sender_profiles SET reply_to_email = 'outreach@fixhubtech.com' WHERE reply_to_email LIKE '%@reply.fixhubtech.com' OR reply_to_email LIKE '%@mail.fixhubtech.com'"))
        except Exception as e:
            logger.warning(f"Sender profile reply_to fix skipped: {e}")

        # Clean up any bad leads where business_name was set to consumer email domains
        try:
            async with engine.connect() as conn:
                conn_auto = await conn.execution_options(isolation_level="AUTOCOMMIT")
                await conn_auto.execute(text("""
                    UPDATE leads 
                    SET business_name = COALESCE(NULLIF(first_name, ''), INITCAP(SPLIT_PART(email, '@', 1))) 
                    WHERE business_name IN ('gmail.com', 'yahoo.com', 'hotmail.com', 'outlook.com', 'icloud.com')
                """))
                await conn_auto.execute(text("""
                    UPDATE inbound_messages 
                    SET classification = 'INTERESTED' 
                    WHERE classification = 'UNSUBSCRIBE' 
                    AND (text_body ILIKE '%fine%' OR text_body ILIKE '%fuck%' OR text_body ILIKE '%hello%' OR text_body ILIKE '%hi%')
                """))
        except Exception as e:
            logger.warning(f"Database cleanup skipped: {e}")

        logger.info("Database tables verified/created successfully.")

        async with async_session_factory() as session:
            user_count = (await session.execute(select(func.count(User.id)))).scalar() or 0
            if user_count == 0:
                logger.info("Database is empty. Seeding initial administrator user and defaults...")
                pw_hash = bcrypt.hashpw(b"changeme", bcrypt.gensalt(12)).decode("utf-8")
                admin_user = User(
                    id=str(uuid.uuid4()),
                    email="joshua@fixhubtech.com",
                    name="Joshua Caleb",
                    password_hash=pw_hash,
                )
                session.add(admin_user)

                profile = SenderProfile(
                    id="default-sender-profile",
                    name="Default — Joshua Caleb",
                    from_name="Joshua Caleb",
                    from_email="outreach@fixhubtech.com",
                    reply_to_email="outreach@fixhubtech.com",
                    company_name="FixHubTech",
                    company_website="https://fixhubtech.com",
                    postal_address="",
                    is_default=True,
                )
                session.add(profile)

                default_settings = [
                    {"key": "company_name", "value": "FixHubTech"},
                    {"key": "company_website", "value": "https://fixhubtech.com"},
                    {"key": "company_tagline", "value": "Web Design & Digital Solutions"},
                    {"key": "owner_name", "value": "Joshua Caleb"},
                    {"key": "owner_title", "value": "Founder & Web Developer"},
                    {"key": "postal_address", "value": ""},
                    {"key": "daily_send_limit", "value": "200"},
                    {"key": "import_chunk_size", "value": "1000"},
                    {"key": "ai_concurrency", "value": "3"},
                    {"key": "email_concurrency", "value": "5"},
                    {"key": "follow_up_delay_days", "value": "3"},
                    {"key": "sending_window_start", "value": "09:00"},
                    {"key": "sending_window_end", "value": "17:00"},
                    {"key": "sending_timezone", "value": "America/New_York"},
                ]
                for s in default_settings:
                    session.add(Setting(id=str(uuid.uuid4()), key=s["key"], value=s["value"]))

                await session.commit()
                logger.info("Initial administrator account and default settings seeded successfully.")

        # Idempotently seed configurable Phase 1 targeting & outreach defaults if missing
        try:
            import json
            from .services.lead_research import (
                DEFAULT_TARGET_MARKETS,
                DEFAULT_TARGET_CATEGORIES,
                DEFAULT_OPENING_TEMPLATE,
                DEFAULT_FOLLOWUP_TEMPLATE,
            )

            phase1_defaults = {
                "discovery_target_markets": json.dumps(DEFAULT_TARGET_MARKETS),
                "discovery_target_categories": json.dumps(DEFAULT_TARGET_CATEGORIES),
                "discovery_daily_target": "40",
                "outreach_opening_template": DEFAULT_OPENING_TEMPLATE,
                "outreach_followup_template": DEFAULT_FOLLOWUP_TEMPLATE,
            }
            async with async_session_factory() as session:
                added_settings = 0
                for k, v in phase1_defaults.items():
                    exists = (await session.execute(select(Setting).where(Setting.key == k))).scalar_one_or_none()
                    if not exists:
                        session.add(Setting(id=str(uuid.uuid4()), key=k, value=v))
                        added_settings += 1
                if added_settings > 0:
                    await session.commit()
                    logger.info(f"Seeded {added_settings} Phase 1 targeting defaults.")
        except Exception as e:
            logger.warning(f"Phase 1 default settings seed skipped: {e}")

        # Idempotently seed Phase 2-5 AI Sales Agent, Follow-Up, and SalesKnowledge defaults
        try:
            phase2_defaults = {
                "ai_auto_reply_enabled": "false",
                "ai_voice_auto_answer": "false",
                "followup_delay_days": "3",
                "followup_max_attempts": "3",
                "wa_outreach_enabled": "false",
                "wa_require_explicit_consent": "true",
                "wa_opener_template_name": "fixhubtech_intro_v1",
                "wa_daily_limit": "12",
                "wa_batch_size": "4",
                "wa_rest_minutes": "90",
            }
            async with async_session_factory() as session:
                added_p2 = 0
                for k, v in phase2_defaults.items():
                    exists = (await session.execute(select(Setting).where(Setting.key == k))).scalar_one_or_none()
                    if not exists:
                        session.add(Setting(id=str(uuid.uuid4()), key=k, value=v))
                        added_p2 += 1

                kb_count = (await session.execute(select(func.count(SalesKnowledge.id)))).scalar() or 0
                if kb_count == 0:
                    seed_kb = [
                        SalesKnowledge(
                            id=str(uuid.uuid4()),
                            category="COMPANY",
                            title="FixHubTech — Studio Overview",
                            content="FixHubTech builds high-converting websites, online booking/ordering portals, and custom web applications for growing businesses globally.",
                            currency="USD",
                            requires_manual_approval=False,
                            is_active=True,
                        ),
                        SalesKnowledge(
                            id=str(uuid.uuid4()),
                            category="SERVICE",
                            title="Conversion Website & Booking Portal",
                            content="Mobile-first business website with fast loading, WhatsApp lead capture, booking or menu inquiry flow, and SEO foundation.",
                            currency="USD",
                            standard_price=1500.0,
                            min_price=1000.0,
                            max_discount_pct=15.0,
                            delivery_timeline="2-3 weeks",
                            requires_manual_approval=False,
                            is_active=True,
                        ),
                        SalesKnowledge(
                            id=str(uuid.uuid4()),
                            category="SERVICE",
                            title="Custom Web App & Dashboard MVP",
                            content="Full-stack web application, customer portal, or internal operations dashboard tailored to business workflows.",
                            currency="USD",
                            standard_price=3500.0,
                            min_price=2500.0,
                            max_discount_pct=10.0,
                            delivery_timeline="4-6 weeks",
                            requires_manual_approval=True,
                            is_active=True,
                        ),
                        SalesKnowledge(
                            id=str(uuid.uuid4()),
                            category="POLICY",
                            title="Pricing & Escalation Policy",
                            content="Never promise custom discounts above max_discount_pct or below min_price. Escalate NDA/contract terms, enterprise scopes, or payment requests directly to Joshua Caleb.",
                            currency="USD",
                            requires_manual_approval=False,
                            is_active=True,
                        ),
                    ]
                    session.add_all(seed_kb)
                    added_p2 += len(seed_kb)

                if added_p2 > 0:
                    await session.commit()
                    logger.info(f"Seeded {added_p2} Phase 2-5 settings and SalesKnowledge defaults.")
        except Exception as e:
            logger.warning(f"Phase 2-5 default seed skipped: {e}")
    except Exception as exc:
        logger.error(f"init_db caught top-level exception: {exc}")
