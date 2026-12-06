from __future__ import annotations

import datetime as dt
import re
from difflib import get_close_matches
from typing import Dict, Tuple
from sqlalchemy.orm import Session

from .models import MessageLog, UserSession
from .schemas import SimulateResponse, StateNode, TenantConfig


RESET_KEYWORDS = {"reset", "restart", "menu", "hi", "hello", "start"}


def _render_template(text: str, context: Dict[str, str]) -> str:
    rendered = text
    for key, val in context.items():
        rendered = rendered.replace(f"{{{key}}}", str(val))
    return rendered


def _validate_input(node: StateNode, text: str) -> bool:
    stripped = text.strip()
    if node.validator == "non_empty":
        return len(stripped) >= 2
    if node.validator == "phone":
        digits = re.sub(r"\D", "", stripped)
        return 8 <= len(digits) <= 15
    if node.validator == "date_slot":
        return len(stripped) >= 3 and any(c.isalnum() for c in stripped)
    return True


def _match_transition(node: StateNode, user_text: str):
    norm = user_text.strip().lower()
    # Exact option number or keyword match first
    for rule in node.transitions:
        if rule.option_index and norm == rule.option_index.lower():
            return rule
        for kw in rule.keywords:
            if kw.lower() in norm:
                return rule

    # Forgiving fuzzy matching for Indian vernacular typos ("timing", "timings", "pric", etc.)
    all_keywords = {kw.lower(): rule for rule in node.transitions for kw in rule.keywords}
    if all_keywords:
        for token in re.findall(r"[a-z0-9]+", norm):
            close = get_close_matches(token, list(all_keywords.keys()), n=1, cutoff=0.78)
            if close:
                return all_keywords[close[0]]
    return None


class FSMEvaluator:
    """Stateless multi-tenant Finite State Machine evaluator backed by SQLAlchemy sessions."""

    def process_message(
        self,
        db: Session,
        tenant: TenantConfig,
        from_number: str,
        raw_body: str,
        message_sid: str | None = None,
    ) -> SimulateResponse:
        # 1. Idempotency / duplicate webhook guard
        if message_sid:
            existing = db.query(MessageLog).filter_by(message_sid=message_sid).first()
            if existing:
                sess = db.query(UserSession).filter_by(tenant_id=tenant.tenant_id, phone_number=from_number).first()
                return SimulateResponse(
                    tenant_id=tenant.tenant_id,
                    business_name=tenant.business_name,
                    previous_state=existing.state_at_event,
                    current_state=sess.current_state if sess else tenant.root_state,
                    reply="[Duplicate webhook ignored safely]",
                    captured_data=(sess.context_data if sess else {}),
                    handover_triggered=bool(sess.handover_active) if sess else False,
                    deduplicated=True,
                )

        # 2. Load or initialize persistent session
        session = (
            db.query(UserSession)
            .filter_by(tenant_id=tenant.tenant_id, phone_number=from_number)
            .first()
        )
        now = dt.datetime.now(dt.timezone.utc)
        timed_out = False

        if session is None:
            session = UserSession(
                tenant_id=tenant.tenant_id,
                phone_number=from_number,
                current_state=tenant.root_state,
                context_data={},
                handover_active=False,
                updated_at=now,
            )
            db.add(session)
            db.flush()
        else:
            updated = session.updated_at
            if updated.tzinfo is None:
                updated = updated.replace(tzinfo=dt.timezone.utc)
            if (now - updated).total_seconds() > tenant.session_timeout_seconds:
                timed_out = True
                session.current_state = tenant.root_state
                session.handover_active = False

        prev_state = session.current_state
        cleaned = raw_body.strip()
        lowered = cleaned.lower()
        context = dict(session.context_data or {})

        db.add(
            MessageLog(
                message_sid=message_sid,
                tenant_id=tenant.tenant_id,
                phone_number=from_number,
                direction="inbound",
                body=cleaned,
                state_at_event=prev_state,
            )
        )

        # 3. Priority check: human handover or explicit reset
        if any(hk in lowered.split() or hk == lowered for hk in tenant.handover_keywords):
            handover_id = "HUMAN_HANDOVER" if "HUMAN_HANDOVER" in tenant.states else tenant.root_state
            session.current_state = handover_id
            session.handover_active = True
            reply = _render_template(tenant.states[handover_id].prompt, context)
            self._commit_outbound(db, tenant.tenant_id, from_number, reply, session)
            return SimulateResponse(
                tenant_id=tenant.tenant_id,
                business_name=tenant.business_name,
                previous_state=prev_state,
                current_state=session.current_state,
                reply=reply,
                captured_data=context,
                handover_triggered=True,
            )

        if lowered in RESET_KEYWORDS and prev_state != tenant.root_state:
            session.current_state = tenant.root_state
            session.handover_active = False
            reply = _render_template(tenant.states[tenant.root_state].prompt, context)
            if timed_out:
                reply = "Welcome back! Your previous session expired.\n\n" + reply
            self._commit_outbound(db, tenant.tenant_id, from_number, reply, session)
            return SimulateResponse(
                tenant_id=tenant.tenant_id,
                business_name=tenant.business_name,
                previous_state=prev_state,
                current_state=session.current_state,
                reply=reply,
                captured_data=context,
                handover_triggered=False,
            )

        # 4. Evaluate active FSM node
        current_node = tenant.states.get(prev_state, tenant.states[tenant.root_state])

        # Try transition matching if transitions exist
        if current_node.transitions:
            matched_rule = _match_transition(current_node, cleaned)
            if matched_rule:
                if matched_rule.save_field:
                    context[matched_rule.save_field] = cleaned
                target_id = matched_rule.target_state
                target_node = tenant.states[target_id]
                session.current_state = tenant.root_state if target_node.terminal else target_id
                session.context_data = context
                session.handover_active = target_node.handover
                reply = _render_template(matched_rule.reply_override or target_node.prompt, context)
                self._commit_outbound(db, tenant.tenant_id, from_number, reply, session)
                return SimulateResponse(
                    tenant_id=tenant.tenant_id,
                    business_name=tenant.business_name,
                    previous_state=prev_state,
                    current_state=session.current_state,
                    reply=reply,
                    captured_data=context,
                    handover_triggered=target_node.handover,
                )

            # On initial greeting at ROOT, simply present root prompt
            if prev_state == tenant.root_state and lowered in RESET_KEYWORDS:
                reply = _render_template(current_node.prompt, context)
                self._commit_outbound(db, tenant.tenant_id, from_number, reply, session)
                return SimulateResponse(
                    tenant_id=tenant.tenant_id,
                    business_name=tenant.business_name,
                    previous_state=prev_state,
                    current_state=session.current_state,
                    reply=reply,
                    captured_data=context,
                    handover_triggered=False,
                )

            reply = current_node.validation_error
            self._commit_outbound(db, tenant.tenant_id, from_number, reply, session)
            return SimulateResponse(
                tenant_id=tenant.tenant_id,
                business_name=tenant.business_name,
                previous_state=prev_state,
                current_state=session.current_state,
                reply=reply,
                captured_data=context,
                handover_triggered=False,
            )

        # 5. Free-form capture node (e.g. name, preferred date/time)
        if not _validate_input(current_node, cleaned):
            reply = current_node.validation_error
            self._commit_outbound(db, tenant.tenant_id, from_number, reply, session)
            return SimulateResponse(
                tenant_id=tenant.tenant_id,
                business_name=tenant.business_name,
                previous_state=prev_state,
                current_state=session.current_state,
                reply=reply,
                captured_data=context,
                handover_triggered=False,
            )

        if current_node.capture_field:
            context[current_node.capture_field] = cleaned

        target_id = current_node.next_state or tenant.root_state
        target_node = tenant.states[target_id]
        session.context_data = context
        session.current_state = tenant.root_state if target_node.terminal else target_id
        session.handover_active = target_node.handover
        reply = _render_template(target_node.prompt, context)
        self._commit_outbound(db, tenant.tenant_id, from_number, reply, session)
        return SimulateResponse(
            tenant_id=tenant.tenant_id,
            business_name=tenant.business_name,
            previous_state=prev_state,
            current_state=session.current_state,
            reply=reply,
            captured_data=context,
            handover_triggered=target_node.handover,
        )

    @staticmethod
    def _commit_outbound(db: Session, tenant_id: str, phone: str, reply: str, session: UserSession):
        session.updated_at = dt.datetime.now(dt.timezone.utc)
        db.add(
            MessageLog(
                tenant_id=tenant_id,
                phone_number=phone,
                direction="outbound",
                body=reply,
                state_at_event=session.current_state,
            )
        )
        db.commit()
