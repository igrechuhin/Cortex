"""Identify the Cortex package at import time independently of the MCP workspace."""

import hashlib
from importlib import metadata
from pathlib import Path

from pydantic import AliasPath, BaseModel, Field

from cortex.experience.workflow_identity import digest

_MAX_BUILD_BYTES = 64 * 1024 * 1024


class _Provenance(BaseModel):
    revision: str = Field(
        validation_alias=AliasPath("vcs_info", "commit_id"), pattern=r"^[a-f0-9]{40}$"
    )


def distribution_revision(package: Path) -> str | None:
    """Only trust a distribution that supplies this exact package."""
    try:
        dist = metadata.distribution("cortex")
        if Path(str(dist.locate_file("cortex"))).resolve() != package:
            return None
        raw = dist.read_text("direct_url.json")
        return _Provenance.model_validate_json(raw).revision if raw else None
    except (OSError, ValueError, metadata.PackageNotFoundError):
        return None


def package_digest(package: Path) -> str | None:
    """Bound the snapshot and decline an incomplete source tree."""
    try:
        entries: dict[str, str] = {}
        budget = _MAX_BUILD_BYTES
        pending = [package]
        while pending:
            for path in pending.pop().iterdir():
                if path.is_symlink():
                    return None
                if path.is_dir():
                    if path.name != "__pycache__":
                        pending.append(path)
                elif path.suffix == ".py":
                    if not path.is_file() or path.stat().st_size > budget:
                        return None
                    body = path.read_bytes()
                    budget -= len(body)
                    relative = path.relative_to(package).as_posix()
                    entries[relative] = hashlib.sha256(body).hexdigest()
        return digest(entries) if "__init__.py" in entries else None
    except OSError:
        return None


# AI: a running server can outlive edits to its installation. Never re-read the
# checkout when a client asks which build was loaded.
_PACKAGE = Path(__file__).resolve().parents[2]
LOADED_BUILD = package_digest(_PACKAGE)
LOADED_REVISION = distribution_revision(_PACKAGE)
