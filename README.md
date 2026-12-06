# Multi-Tenant WhatsApp Bot — Config-Driven FSM Engine

A production-ready **FastAPI + SQLAlchemy 2.0 + Pydantic v2** conversational automation engine enabling a single backend instance to power unlimited local businesses via isolated JSON declarative state schemas.

## Live Interactive Studio (GitHub Pages)
- **Interactive FSM Simulator**: https://parshvashah2008.github.io/whatsapp-bot/

## Key Engineering Highlights
- **Zero-Redeploy Tenant Onboarding**: Drop a JSON schema into `tenants/` and call `POST /tenants/{tenant_id}/reload` to update dialogue trees without restarting the server.
- **Hexagonal / Ports & Adapters**: Decouples Twilio webhook transport (`/webhook/twilio`) from deterministic FSM state evaluation (`app/fsm.py`).
- **Idempotency & Fuzzy Matching**: Handles duplicate/out-of-order cellular webhook retries cleanly using `MessageSid` locks and tolerates vernacular typos (e.g. `timingz` -> `timings`).
- **Human Handover**: Typing `agent`, `human`, or business-specific escalation keywords flags the session and alerts the front desk.

## Run Locally
```bash
pip install -r requirements.txt
pytest -v
uvicorn app.main:app --reload
```
Then open `http://localhost:8000` for the interactive WhatsApp FSM studio & `/docs` for Swagger API docs.
