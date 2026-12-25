"""Live runtime registry of loaded plugins (avoids mutating FastAPI routes on reload)."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from kanadroute_sdk import PluginManifest, ProviderPlugin
from pydantic import BaseModel


@dataclass
class PluginRuntime:
    """In-memory handle for a loaded ProviderPlugin."""

    manifest: PluginManifest
    instance: ProviderPlugin
    config: BaseModel
    http_client: httpx.AsyncClient
    install_dir: Path
    source: str  # builtin | uploaded
    module_names: list[str] = field(default_factory=list)
    added_sys_paths: list[str] = field(default_factory=list)
    deps_dir: Path | None = None
    has_native_extensions: bool = False
    status: str = "active"  # active | error | restart_required | disabled
    error_message: str | None = None
    in_flight: int = 0
    draining: bool = False
    drain_event: asyncio.Event = field(default_factory=asyncio.Event)

    def __post_init__(self) -> None:
        self.drain_event.set()

    def enter(self) -> bool:
        if self.draining or self.status != "active":
            return False
        self.in_flight += 1
        self.drain_event.clear()
        return True

    def exit(self) -> None:
        self.in_flight = max(0, self.in_flight - 1)
        if self.in_flight == 0:
            self.drain_event.set()


class PluginRegistry:
    """Thread-safe map of currently active plugin runtimes."""

    def __init__(self) -> None:
        self._plugins: dict[str, PluginRuntime] = {}
        self._lock = threading.RLock()

    def set(self, runtime: PluginRuntime) -> None:
        with self._lock:
            self._plugins[runtime.manifest.id] = runtime

    def get(self, plugin_id: str) -> PluginRuntime | None:
        with self._lock:
            return self._plugins.get(plugin_id)

    def pop(self, plugin_id: str) -> PluginRuntime | None:
        with self._lock:
            return self._plugins.pop(plugin_id, None)

    def all(self) -> list[PluginRuntime]:
        with self._lock:
            return list(self._plugins.values())

    def active(self) -> list[PluginRuntime]:
        with self._lock:
            return [r for r in self._plugins.values() if r.status == "active" and not r.draining]

    def summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                pid: {
                    "id": rt.manifest.id,
                    "name": rt.manifest.name,
                    "version": rt.manifest.version,
                    "source": rt.source,
                    "status": rt.status,
                    "in_flight": rt.in_flight,
                    "draining": rt.draining,
                    "capabilities": [c.value for c in rt.manifest.capabilities],
                    "regions": rt.manifest.regions,
                }
                for pid, rt in self._plugins.items()
            }
