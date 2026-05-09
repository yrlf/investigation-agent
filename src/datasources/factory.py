"""Datasource registry and factory."""
from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from .base import DataSource

_REGISTRY: dict[str, Callable[[], DataSource]] = {}
_INSTANCE: DataSource | None = None


def register_datasource(name: str, factory: Callable[[], DataSource]) -> None:
    _REGISTRY[name.lower()] = factory


def _default_factory() -> DataSource:
    from .openrca import OpenRCADataSource

    root = os.getenv("OPENRCA_DATA_ROOT")
    system = os.getenv("OPENRCA_SYSTEM", "Bank")
    if root is None:
        repo_root = Path(__file__).resolve().parents[2]
        root = str(repo_root / "data" / "openrca_sample")
    # Pass root as a plain string so fsspec can route it: s3:// / gs:// /
    # local path are all handled inside OpenRCADataSource.
    return OpenRCADataSource(dataset_root=root, system=system)


register_datasource("openrca", _default_factory)


def get_datasource(name: str | None = None, *, refresh: bool = False) -> DataSource:
    """Return a singleton DataSource for the configured backend."""
    global _INSTANCE
    if _INSTANCE is not None and not refresh:
        return _INSTANCE

    name = (name or os.getenv("DATASOURCE", "openrca")).lower()
    factory = _REGISTRY.get(name)
    if factory is None:
        raise ValueError(
            f"Unknown DATASOURCE={name!r}. Registered: {sorted(_REGISTRY)}"
        )
    _INSTANCE = factory()
    return _INSTANCE


def reset_datasource() -> None:
    global _INSTANCE
    _INSTANCE = None


__all__ = ["get_datasource", "register_datasource", "reset_datasource"]
