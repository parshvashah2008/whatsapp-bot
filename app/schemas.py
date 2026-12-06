from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


ValidatorType = Literal["choice", "non_empty", "date_slot", "phone", "any"]


class TransitionRule(BaseModel):
    """Maps a normalized keyword, option number, or fallback rule to a target state."""
    keywords: List[str] = Field(default_factory=list)
    option_index: Optional[str] = None
    target_state: str
    save_field: Optional[str] = None
    reply_override: Optional[str] = None


class StateNode(BaseModel):
    """Single node inside a tenant's declarative Finite State Machine graph."""
    id: str
    prompt: str
    validator: ValidatorType = "any"
    validation_error: str = "Sorry, I didn't quite catch that. Please choose a valid option."
    capture_field: Optional[str] = None
    next_state: Optional[str] = None
    transitions: List[TransitionRule] = Field(default_factory=list)
    terminal: bool = False
    handover: bool = False


class TenantConfig(BaseModel):
    """Isolated declarative tenant schema enabling zero-redeploy onboarding."""
    tenant_id: str
    business_name: str
    twilio_number: str
    category: str
    session_timeout_seconds: int = 7200
    root_state: str = "ROOT"
    handover_keywords: List[str] = Field(default_factory=lambda: ["agent", "human", "support", "help"])
    states: Dict[str, StateNode]


class SimulateRequest(BaseModel):
    tenant_id: str
    from_number: str = "+919820011223"
    body: str
    message_sid: Optional[str] = None


class SimulateResponse(BaseModel):
    tenant_id: str
    business_name: str
    previous_state: str
    current_state: str
    reply: str
    captured_data: Dict[str, Any]
    handover_triggered: bool
    deduplicated: bool = False
