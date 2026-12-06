from __future__ import annotations

import os
from pathlib import Path
from fastapi import Depends, FastAPI, Form, HTTPException, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .config_loader import TenantRegistry
from .fsm import FSMEvaluator
from .models import create_db_session_factory
from .schemas import SimulateRequest, SimulateResponse

BASE_DIR = Path(__file__).resolve().parent.parent
TENANTS_DIR = BASE_DIR / "tenants"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'whatsapp_fsm.db'}")

SessionLocal = create_db_session_factory(DATABASE_URL)
registry = TenantRegistry(TENANTS_DIR)
evaluator = FSMEvaluator()

app = FastAPI(
    title="Multi-Tenant WhatsApp FSM Engine",
    description="Configuration-driven Finite State Machine backend serving multiple businesses from isolated JSON schemas.",
    version="1.0.0",
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.get("/")
def serve_simulator():
    index_file = BASE_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {"service": "whatsapp-fsm-engine", "tenants": [t.tenant_id for t in registry.list_tenants()]}


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "tenants_loaded": len(registry.list_tenants()),
        "tenant_ids": [t.tenant_id for t in registry.list_tenants()],
    }


@app.get("/tenants")
def list_tenants():
    return [t.model_dump() for t in registry.list_tenants()]


@app.post("/tenants/{tenant_id}/reload")
def hot_reload_tenant(tenant_id: str):
    try:
        cfg = registry.reload_tenant(tenant_id)
        return {"status": "reloaded", "tenant_id": cfg.tenant_id, "states": list(cfg.states.keys())}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/simulate", response_model=SimulateResponse)
def simulate_turn(payload: SimulateRequest, db: Session = Depends(get_db)):
    try:
        tenant = registry.get(payload.tenant_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return evaluator.process_message(
        db=db,
        tenant=tenant,
        from_number=payload.from_number,
        raw_body=payload.body,
        message_sid=payload.message_sid,
    )


@app.post("/webhook/twilio")
def twilio_webhook(
    From: str = Form(...),
    To: str = Form(...),
    Body: str = Form(""),
    MessageSid: str = Form(None),
    db: Session = Depends(get_db),
):
    try:
        tenant = registry.resolve_by_number(To)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    result = evaluator.process_message(
        db=db,
        tenant=tenant,
        from_number=From.replace("whatsapp:", "").strip(),
        raw_body=Body,
        message_sid=MessageSid,
    )
    twiml = f'<?xml version="1.0" encoding="UTF-8"?><Response><Message>{result.reply}</Message></Response>'
    return Response(content=twiml, media_type="application/xml")
