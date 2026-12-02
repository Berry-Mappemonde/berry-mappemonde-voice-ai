"""Mount optional FastAPI routers when their modules are already importable.

Known extension modules are probed with ``importlib``. A missing module is
skipped. An import or mount failure is recorded and the next module still
runs. Nothing in this module opens a socket.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import sys
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from fastapi import APIRouter, FastAPI

logger = logging.getLogger(__name__)

KNOWN_EXTENSIONS: tuple[str, ...] = (
    "voice_ai.web",
    "voice_ai.demo_ui",
    "voice_ai.observability",
    "voice_ai.offline_pack",
    "voice_ai.compliance",
    "voice_ai.outreach",
)

_STATE_ATTR = "integrator_extensions"


class _NoRouter(Exception):
    """The module imported and did not export a router."""


@dataclass(frozen=True)
class MountedExtension:
    """One extension whose router is now on the app."""

    module: str
    via: str

    def to_dict(self) -> dict[str, str]:
        return {"module": self.module, "via": self.via}


@dataclass(frozen=True)
class SkippedExtension:
    """One extension that was not mounted.

    ``reason`` is ``missing`` when the module is not importable,
    ``no-router`` when it imported and exported nothing to mount, and
    ``already-mounted`` when this process already attached it.
    """

    module: str
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {"module": self.module, "reason": self.reason}


@dataclass(frozen=True)
class ExtensionFailure:
    """One extension that raised while importing or mounting."""

    module: str
    error: str

    def to_dict(self) -> dict[str, str]:
        return {"error": self.error, "module": self.module}


@dataclass(frozen=True)
class ExtensionReport:
    """Result of one ``mount_available_extensions`` call."""

    mounted: tuple[MountedExtension, ...]
    skipped: tuple[SkippedExtension, ...]
    errors: tuple[ExtensionFailure, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "errors": [item.to_dict() for item in self.errors],
            "mounted": [item.to_dict() for item in self.mounted],
            "skipped": [item.to_dict() for item in self.skipped],
        }


def mount_available_extensions(
    app: FastAPI,
    *,
    modules: tuple[str, ...] | list[str] | None = None,
) -> ExtensionReport:
    """Attach routers from optional extension modules.

    ``modules`` defaults to :data:`KNOWN_EXTENSIONS`. Pass an explicit list
    to probe a name that is not in that tuple yet. Each name is isolated:
    a failure does not stop the rest of the list.
    """
    names = tuple(KNOWN_EXTENSIONS if modules is None else modules)
    mounted_names = _mounted_names(app)
    mounted: list[MountedExtension] = []
    skipped: list[SkippedExtension] = []
    errors: list[ExtensionFailure] = []
    for name in names:
        if name in mounted_names:
            skipped.append(SkippedExtension(name, "already-mounted"))
            continue
        loaded = _load_extension(name)
        if loaded is None:
            logger.debug("extension %s is not installed", name)
            skipped.append(SkippedExtension(name, "missing"))
            continue
        if isinstance(loaded, BaseException):
            text = _error_text(loaded)
            logger.warning("extension %s failed: %s", name, text)
            errors.append(ExtensionFailure(name, text))
            continue
        try:
            via = _attach(app, loaded)
        except _NoRouter:
            skipped.append(SkippedExtension(name, "no-router"))
            continue
        except Exception as exc:  # noqa: BLE001 - one extension must not stop the others
            text = _error_text(exc)
            logger.warning("extension %s failed: %s", name, text)
            errors.append(ExtensionFailure(name, text))
            continue
        mounted_names.add(name)
        mounted.append(MountedExtension(name, via))
    return ExtensionReport(tuple(mounted), tuple(skipped), tuple(errors))


def _mounted_names(app: FastAPI) -> set[str]:
    current = getattr(app.state, _STATE_ATTR, None)
    if isinstance(current, set):
        return current
    names: set[str] = set()
    setattr(app.state, _STATE_ATTR, names)
    return names


def _load_extension(module_name: str) -> ModuleType | BaseException | None:
    try:
        spec = importlib.util.find_spec(module_name)
    except (ImportError, ValueError, AttributeError) as exc:
        return exc
    if spec is None:
        return None
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        sys.modules.pop(module_name, None)
        missing = exc.name or ""
        if missing == module_name:
            return None
        return exc
    except Exception as exc:  # noqa: BLE001 - a broken extension is reported, not raised
        sys.modules.pop(module_name, None)
        return exc


def _attach(app: FastAPI, module: ModuleType) -> str:
    mount = getattr(module, "mount", None)
    if mount is not None:
        if not callable(mount):
            raise TypeError("mount must be callable")
        mount(app)
        return "mount"
    routers = getattr(module, "routers", None)
    if routers is not None:
        if not isinstance(routers, (list, tuple)) or not routers:
            raise TypeError("routers must be a non-empty list or tuple of APIRouter")
        for router in routers:
            _include(app, module, router)
        return "routers"
    router = getattr(module, "router", None)
    # `from package.router import ...` binds the submodule on `router`.
    # That module is not an APIRouter, so keep looking for get_router().
    if isinstance(router, ModuleType):
        router = None
    if router is not None:
        _include(app, module, router)
        return "router"
    factory = getattr(module, "get_router", None)
    if factory is not None:
        if not callable(factory):
            raise TypeError("get_router must be callable")
        _include(app, module, factory())
        return "get_router"
    raise _NoRouter()


def _include(app: FastAPI, module: ModuleType, router: object) -> None:
    if not isinstance(router, APIRouter):
        raise TypeError("expected an APIRouter")
    prefix = getattr(module, "router_prefix", "")
    if prefix is None:
        prefix = ""
    if not isinstance(prefix, str):
        raise TypeError("router_prefix must be a string")
    if prefix:
        app.include_router(router, prefix=prefix)
        return
    app.include_router(router)


def _error_text(exc: BaseException) -> str:
    detail = " ".join(str(exc).split())
    if detail:
        return f"{type(exc).__name__}: {detail}"
    return type(exc).__name__
