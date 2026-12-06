from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config_loader import TenantRegistry
from app.fsm import FSMEvaluator
from app.main import app
from app.models import Base


def _make_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


def test_multi_tenant_isolation_and_booking_flow():
    registry = TenantRegistry(Path(__file__).resolve().parent.parent / "tenants")
    fsm = FSMEvaluator()
    db = _make_session()

    salon = registry.get("glamour_salon")
    academy = registry.get("apex_academy")

    # Same phone number chats with two completely different tenants concurrently
    phone = "+919820012345"
    r1 = fsm.process_message(db, salon, phone, "1", message_sid="SM_001")
    assert r1.current_state == "SELECT_SERVICE"

    r2 = fsm.process_message(db, academy, phone, "1", message_sid="SM_002")
    assert r2.current_state == "SELECT_GRADE"

    # Complete salon booking flow
    r3 = fsm.process_message(db, salon, phone, "1", message_sid="SM_003")
    assert r3.current_state == "SELECT_STYLIST"
    r4 = fsm.process_message(db, salon, phone, "priya", message_sid="SM_004")
    assert r4.current_state == "SELECT_SLOT"
    r5 = fsm.process_message(db, salon, phone, "Tomorrow 5 PM", message_sid="SM_005")
    assert r5.current_state == "ASK_NAME"
    r6 = fsm.process_message(db, salon, phone, "Aarav Patel", message_sid="SM_006")
    assert "Booking Confirmed" in r6.reply
    assert r6.current_state == "ROOT"  # resets cleanly after terminal state


def test_idempotency_and_fuzzy_matching():
    registry = TenantRegistry(Path(__file__).resolve().parent.parent / "tenants")
    fsm = FSMEvaluator()
    db = _make_session()
    salon = registry.get("glamour_salon")

    # Fuzzy match "timingz" -> TIMINGS_INFO
    r1 = fsm.process_message(db, salon, "+919999900000", "timingz", message_sid="SM_DUP_1")
    assert "Open Daily" in r1.reply

    # Duplicate Twilio MessageSid replay must be ignored safely
    r_dup = fsm.process_message(db, salon, "+919999900000", "timingz", message_sid="SM_DUP_1")
    assert r_dup.deduplicated is True


def test_human_handover_and_fastapi_endpoints():
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["tenants_loaded"] == 3

    res = client.post(
        "/simulate",
        json={"tenant_id": "surat_textiles", "from_number": "+919876543210", "body": "sales"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["handover_triggered"] is True
    assert body["current_state"] == "HUMAN_HANDOVER"
