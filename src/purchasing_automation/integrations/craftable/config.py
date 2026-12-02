"""Non-secret Craftable settings. Route IDs are navigation settings, not catalog IDs."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from types import MappingProxyType
from typing import Mapping
from urllib.parse import urlsplit


class CraftableConfigurationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CraftableConfig:
    stores: Mapping[str, str] = field(default_factory=dict)
    base_url: str = "https://app.craftable.com"
    username_env: str = "CRAFTABLE_USERNAME"
    password_env: str = "CRAFTABLE_PASSWORD"
    headless: bool = False
    timeout_seconds: float = 45

    def __post_init__(self) -> None:
        if not isinstance(self.base_url, str):
            raise CraftableConfigurationError("craftable.base_url must be an HTTPS origin.")
        try:
            url = urlsplit(self.base_url)
            port = url.port
            if port == 0:
                raise ValueError("Port must be positive.")
        except ValueError as exc:
            raise CraftableConfigurationError("craftable.base_url must be a valid HTTPS origin.") from exc
        if url.scheme != "https" or not url.netloc or url.username or url.password or url.query or url.fragment:
            raise CraftableConfigurationError("craftable.base_url must be an HTTPS origin without credentials.")
        if any(char.isspace() for char in self.base_url):
            raise CraftableConfigurationError("craftable.base_url must not contain whitespace.")
        if url.path not in {"", "/"}:
            raise CraftableConfigurationError("craftable.base_url must not contain a path.")
        if not isinstance(self.headless, bool):
            raise CraftableConfigurationError("craftable.headless must be a boolean.")
        timeout = self.timeout_seconds
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not isfinite(timeout) or timeout <= 0:
            raise CraftableConfigurationError("craftable.timeout_seconds must be a finite positive number.")
        for name in ("username_env", "password_env"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.isidentifier():
                raise CraftableConfigurationError(f"craftable.{name} must name an environment variable.")
        if not isinstance(self.stores, Mapping):
            raise CraftableConfigurationError("craftable.stores must map store names to navigation IDs.")
        stores: dict[str, str] = {}
        seen: set[str] = set()
        for name, route in self.stores.items():
            if not isinstance(name, str) or not name.strip() or name.strip().casefold() in seen:
                raise CraftableConfigurationError("Craftable store names must be nonblank and unique.")
            if not isinstance(route, str) or not route.isascii() or not route.isdigit():
                raise CraftableConfigurationError(f"Craftable navigation ID for {name!r} must be a numeric string.")
            seen.add(name.strip().casefold())
            stores[name.strip()] = route
        object.__setattr__(self, "stores", MappingProxyType(stores))
        object.__setattr__(self, "base_url", self.base_url.rstrip("/"))
