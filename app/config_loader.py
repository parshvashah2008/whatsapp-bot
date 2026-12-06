from __future__ import annotations

import json
from pathlib import Path
from typing import Dict
from .schemas import TenantConfig


class TenantRegistry:
    """Loads, validates, and hot-reloads isolated tenant JSON FSM configs in memory."""

    def __init__(self, tenants_dir: str | Path):
        self.tenants_dir = Path(tenants_dir)
        self._configs: Dict[str, TenantConfig] = {}
        self._number_index: Dict[str, str] = {}
        self.reload_all()

    def reload_all(self) -> Dict[str, TenantConfig]:
        configs: Dict[str, TenantConfig] = {}
        number_index: Dict[str, str] = {}
        if self.tenants_dir.exists():
            for file in sorted(self.tenants_dir.glob("*.json")):
                raw = json.loads(file.read_text(encoding="utf-8"))
                cfg = TenantConfig.model_validate(raw)
                configs[cfg.tenant_id] = cfg
                number_index[cfg.twilio_number.strip()] = cfg.tenant_id
        self._configs = configs
        self._number_index = number_index
        return self._configs

    def reload_tenant(self, tenant_id: str) -> TenantConfig:
        file = self.tenants_dir / f"{tenant_id}.json"
        if not file.exists():
            raise KeyError(f"Tenant schema '{tenant_id}.json' not found")
        cfg = TenantConfig.model_validate(json.loads(file.read_text(encoding="utf-8")))
        self._configs[cfg.tenant_id] = cfg
        self._number_index[cfg.twilio_number.strip()] = cfg.tenant_id
        return cfg

    def get(self, tenant_id: str) -> TenantConfig:
        if tenant_id not in self._configs:
            raise KeyError(f"Unknown tenant_id: {tenant_id}")
        return self._configs[tenant_id]

    def resolve_by_number(self, to_number: str) -> TenantConfig:
        cleaned = to_number.replace("whatsapp:", "").strip()
        tenant_id = self._number_index.get(cleaned)
        if not tenant_id:
            raise KeyError(f"No tenant configured for Twilio number {cleaned}")
        return self._configs[tenant_id]

    def list_tenants(self) -> list[TenantConfig]:
        return list(self._configs.values())
