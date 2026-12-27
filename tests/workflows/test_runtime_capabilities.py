"""Runtime build, public contract, and transport evidence."""

import json
from importlib import metadata
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import BaseModel

from cortex.tools.session import phase_contracts
from cortex.tools.session.connection_health import health_check
from cortex.tools.session.connection_models import MCPHealthCheckResponse
from cortex.tools.session.readiness_capabilities import Capabilities
from cortex.tools.session.runtime_build import (
    LOADED_BUILD,
    distribution_revision,
    package_digest,
)
from cortex.tools.session.runtime_capabilities import (
    RuntimeEvidence,
    contract_digest,
    runtime_evidence,
)


def test_source_build_ignores_workspace_and_captures_package_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = tmp_path / "package"
    package.mkdir()
    assert package_digest(package) is None
    _ = (package / "__init__.py").write_text("version = '1.2.0'")
    (package / "tools").mkdir()
    module = package / "tools/server.py"
    _ = module.write_text("old = True")
    older = package_digest(package)
    assert older and LOADED_BUILD
    with patch("cortex.tools.session.runtime_build._MAX_BUILD_BYTES", 1):
        assert package_digest(package) is None

    monkeypatch.chdir(tmp_path)
    _ = (tmp_path / "consumer.py").write_text("caller = True")
    assert package_digest(package) == older
    _ = module.write_text("old = False")
    assert package_digest(package) not in {None, older}
    (package / "link").symlink_to(module)
    assert package_digest(package) is None
    assert package_digest(tmp_path / "missing") is None


def test_installed_revision_requires_matching_distribution(tmp_path: Path) -> None:
    revision = "c" * 40
    with patch("cortex.tools.session.runtime_build.metadata.distribution") as dist:
        installation = dist.return_value
        installation.locate_file.return_value = tmp_path
        installation.read_text.return_value = json.dumps(
            {"vcs_info": {"commit_id": revision}, "url": "private-sentinel"}
        )
        assert distribution_revision(tmp_path) == revision
        assert distribution_revision(tmp_path / "other") is None
        for raw in (None, "{", '{"vcs_info":{"commit_id":"HEAD"}}'):
            installation.read_text.return_value = raw
            assert distribution_revision(tmp_path) is None
        dist.side_effect = metadata.PackageNotFoundError
        assert distribution_revision(tmp_path) is None


async def test_public_identity_is_stable_and_does_not_record_usage() -> None:
    with (
        patch("cortex.core.mcp_stability_usage._resolve_root_and_managers") as load,
        patch("cortex.core.mcp_stability._run_tool_with_telemetry") as record,
        patch("subprocess.Popen") as launch,
        patch("socket.socket.connect") as connect,
        patch("pathlib.Path.write_bytes") as write,
        patch("pathlib.Path.write_text") as save,
    ):
        raw = await health_check()
        outcome = MCPHealthCheckResponse.model_validate_json(raw)
        for call in (load, record, launch, connect, write, save):
            call.assert_not_called()
    assert len(raw.encode()) < 16384
    assert outcome.health and outcome.runtime
    assert outcome.runtime.build == LOADED_BUILD
    assert outcome.runtime.fingerprint
    assert "contract" in outcome.runtime.surface.handoff
    assert "implement/code" in outcome.runtime.surface.phases


async def test_incomplete_inventory_and_errors_preserve_transport() -> None:
    inventory = await Capabilities.inspect()
    inventory.tools = None
    assert runtime_evidence(inventory).fingerprint is None
    with patch.object(Capabilities, "inspect", side_effect=OSError("private-sentinel")):
        raw = await health_check()
    assert "private-sentinel" not in raw
    response = MCPHealthCheckResponse.model_validate_json(raw)
    assert response.health and response.runtime is None


async def test_fingerprint_tracks_semantic_drift_and_filters_private_tools() -> None:
    inventory = await Capabilities.inspect()
    inventory.tools = {"pipeline_handoff", "plan", "private-sentinel"}
    base = runtime_evidence(inventory)
    assert base.fingerprint and "private-sentinel" not in base.model_dump_json()
    surface = base.surface
    surface.handoff.reverse()
    surface.plan.reverse()
    assert surface.tools
    surface.tools.reverse()
    assert surface.fingerprint() == base.fingerprint
    for field in (inventory.handoff, inventory.plan, inventory.tools):
        removed = min(field)
        field.remove(removed)
        assert runtime_evidence(inventory).fingerprint != base.fingerprint
        field.add(removed)
    surface.handoff.remove("contract")
    with pytest.raises(ValueError, match="Inconsistent runtime"):
        _ = RuntimeEvidence.model_validate_json(base.model_dump_json())


def test_phase_fingerprint_covers_types_and_required_fields() -> None:
    class Initial(BaseModel):
        count: int
        label: str

    class Reordered(BaseModel):
        label: str
        count: int

    class Changed(BaseModel):
        count: str
        label: str

    models = phase_contracts.RESULT_MODELS["implement"]
    with patch.dict(models, code=Initial):
        original = contract_digest("implement", "code")
    with patch.dict(models, code=Reordered):
        assert original == contract_digest("implement", "code")
    with patch.dict(models, code=Changed):
        assert original != contract_digest("implement", "code")
