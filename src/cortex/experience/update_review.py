"""Public, bounded evidence from the managed installer. No local paths or hooks."""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from cortex.experience.decision_authority import DecisionDigest

UPDATE_PIPELINE = "managed_update"

type _Revision = Annotated[str, Field(pattern="^[0-9a-f]{40}$")]
type _Asset = Annotated[
    str,
    Field(
        pattern=r"^(codex|claude)/(hooks|launcher|skills|synapse|docs|manifest|startup)$"
    ),
]


class UpdateReason(StrEnum):
    PIN = "synapse_pin"
    HOST = "host_policy"


class UpdateDifference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    reason: UpdateReason
    target: _Revision
    checkout: _Revision
    managed_policy: DecisionDigest | None = None
    pin: _Revision
    previous: _Revision | DecisionDigest
    proposed: _Revision | DecisionDigest
    affected: tuple[_Asset, ...] = Field(min_length=1, max_length=14)

    @property
    def required_action(self) -> str:
        if self.reason == UpdateReason.PIN:
            return "Review the Synapse pin and align main and Synapse independently"
        return "Review assets, reinstall and verify trust on both hosts"


def affected_assets(before: dict[str, str], after: dict[str, str]) -> tuple[str, ...]:
    groups: set[str] = set()
    for name in before.keys() | after.keys():
        if before.get(name) == after.get(name):
            continue
        host, _, path = name.partition("/")
        if host not in ("codex", "claude"):
            raise ValueError("Unexpected host asset")
        relative = path.removeprefix("plugins/cortex/")
        category = relative.partition("/")[0]
        if category in ("hooks", "skills", "synapse", "docs"):
            groups.add(f"{host}/{category}")
        elif category == "dist":
            groups.add(f"{host}/startup")
        elif category == ".mcp.json":
            groups.add(f"{host}/launcher")
        else:
            groups.add(f"{host}/manifest")
    return tuple(sorted(groups))
