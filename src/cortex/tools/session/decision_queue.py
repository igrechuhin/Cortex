"""Passive operator queue reads and exact imports through the decision owner."""

import json
import sqlite3
from enum import StrEnum
from pathlib import Path

from fastmcp.server.dependencies import get_access_token, get_context
from mcp.server.auth.provider import principal_components
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from cortex.core.operator_plan_holds import read_administrator_policy
from cortex.core.runtime_state import RuntimeDatabase, runtime_database_location
from cortex.core.runtime_state_git import project_state_key
from cortex.experience.decision_authority import (
    DecisionDigest,
    DecisionId,
    Principal,
    decision_time,
)
from cortex.experience.decision_store import decision_transaction, stored_decision
from cortex.experience.decisions import (
    DecisionCommand,
    DecisionOperation,
    process_decision,
)
from cortex.experience.workflow_identity import digest

from .queue_sources import (
    NextAction,
    QueueItem,
    QueueSource,
    project_queue,
    review_is_current,
    review_item,
)
from .timeline_projection import PageCursor

_POLICY = Path("/etc/cortex-decision-queue.json")
_MAX_PROJECTS = 8
_CURSOR_SECONDS = 300
_Reader = tuple[Principal, Principal, Principal]


class _Grant(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    server_root: str
    reader: _Reader | None
    project_root: str
    can_import: bool = False


class QueueAccess(BaseModel):
    principal: _Reader | None
    server: DecisionDigest
    projects: dict[str, Path] = Field(default_factory=dict)
    imports: set[str] = Field(default_factory=set)


def _principal(importing: bool) -> tuple[_Reader | None, bool]:
    token = get_access_token()
    if token is None:
        if get_context().transport != "stdio":
            raise PermissionError
        return None, True
    if "cortex:queue:read" not in token.scopes:
        raise PermissionError
    if importing and "cortex:queue:import" not in token.scopes:
        raise PermissionError
    if token.expires_at is not None and token.expires_at <= decision_time().timestamp():
        raise PermissionError
    client, issuer, subject = principal_components(token)
    if not client or not issuer or not subject:
        raise PermissionError
    return (client, issuer, subject), "cortex:queue:import" in token.scopes


def queue_access(root: Path, *, importing: bool = False) -> QueueAccess:
    """The client never supplies a project location or chooses an identity."""
    principal, can_import = _principal(importing)
    location = root.resolve(strict=True)
    access = QueueAccess(principal=principal, server=project_state_key(location))
    server = str(location)
    rows = TypeAdapter(list[_Grant]).validate_json(read_administrator_policy(_POLICY))
    for row in rows:
        # AI: No path operations on another reader's project, even for counting.
        if row.server_root != server or row.reader != access.principal:
            continue
        path = Path(row.project_root)
        key = project_state_key(path)
        if key in access.projects or len(access.projects) == _MAX_PROJECTS:
            raise PermissionError
        if (
            not path.is_absolute()
            or str(path) != row.project_root
            or ".." in path.parts
        ):
            raise PermissionError
        access.projects[key] = path
        if can_import and row.can_import:
            access.imports.add(key)
    if not access.projects:
        raise PermissionError
    return access


def authorized_root(access: QueueAccess, project: str) -> Path:
    path = access.projects.get(project)
    if path is None or path.resolve(strict=True) != path or not path.is_dir():
        raise PermissionError
    return path


class _Cursor(PageCursor):
    expires: int = Field(gt=0)


class _Query(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    search: str = Field(default="", max_length=128)
    limit: int = Field(default=12, ge=1, le=24)
    cursor: _Cursor | None = None
    project: DecisionDigest | None = None
    item_id: DecisionDigest | None = None
    revision: DecisionDigest | None = None

    def validate_shape(self) -> None:
        if self.item_id:
            if self.model_fields_set != {"project", "item_id", "revision"}:
                raise ValueError
            if not self.project or not self.revision:
                raise ValueError
        elif self.revision is not None:
            raise ValueError


class _Snapshot(BaseModel):
    items: list[QueueItem] = Field(default_factory=list[QueueItem])
    unavailable: dict[str, list[QueueSource]] = Field(default_factory=dict)
    limited: dict[str, list[QueueSource]] = Field(default_factory=dict)


def _snapshot(access: QueueAccess, query: _Query) -> _Snapshot:
    snapshot = _Snapshot()
    projects = [query.project] if query.project else sorted(access.projects)
    for project in projects:
        if project not in access.projects:
            raise PermissionError
        try:
            inventory = project_queue(authorized_root(access, project))
        except (OSError, RuntimeError):
            snapshot.unavailable[project] = list(QueueSource)
            continue
        if inventory.unavailable:
            snapshot.unavailable[project] = inventory.unavailable
        if inventory.limited:
            snapshot.limited[project] = inventory.limited
        for row in inventory.items:
            if project not in access.imports and row.next_action == NextAction.SUBMIT:
                row = row.model_copy(update={"next_action": NextAction.HOST})
            public = " ".join((row.source, row.action, row.scope, row.state))
            if query.search.casefold() in public.casefold():
                snapshot.items.append(row)
    snapshot.items.sort(key=lambda row: (row.project, row.source, row.item_id))
    return snapshot


def _inspect(snapshot: _Snapshot, query: _Query, access: QueueAccess) -> str:
    for item in snapshot.items:
        if item.item_id == query.item_id:
            root = authorized_root(access, item.project)
            if item.revision != query.revision or not review_is_current(root, item):
                return json.dumps({"status": "stale"})
            return json.dumps({"status": "ok", "item": item.model_dump(mode="json")})
    return json.dumps({"status": "unavailable"})


def _page(snapshot: _Snapshot, query: _Query, access: QueueAccess) -> str:
    now = int(decision_time().timestamp())
    scope = digest(
        [
            access.server,
            access.principal,
            sorted(access.projects),
            sorted(access.imports),
            query.model_dump(exclude={"cursor"}),
            [item.revision for item in snapshot.items],
            snapshot.unavailable,
            snapshot.limited,
        ]
    )
    cursor = query.cursor
    offset = cursor.offset if cursor else 0
    if cursor and (
        cursor.expires <= now
        or cursor.anchor != digest([scope, offset, cursor.expires])
        or offset >= len(snapshot.items)
    ):
        return json.dumps({"status": "stale_cursor"})
    end = offset + query.limit
    expires = cursor.expires if cursor else now + _CURSOR_SECONDS
    return _encode(snapshot, offset, end, scope, expires)


def _encode(
    snapshot: _Snapshot, offset: int, end: int, scope: str, expires: int
) -> str:
    cursor = None
    if end < len(snapshot.items):
        cursor = _Cursor(
            offset=end, anchor=digest([scope, end, expires]), expires=expires
        ).model_dump()
    return json.dumps(
        {
            "status": "ok",
            "count": len(snapshot.items),
            "items": [
                row.model_dump(mode="json") for row in snapshot.items[offset:end]
            ],
            "cursor": cursor,
            "unavailable": snapshot.unavailable,
            "limited": snapshot.limited,
        },
        ensure_ascii=False,
    )


def read_queue(root: Path, data: object) -> str:
    try:
        raw = (
            data if isinstance(data, str) else json.dumps({} if data is None else data)
        )
        if len(raw.encode()) > 4096:
            raise ValueError
        query = _Query.model_validate_json(raw)
        query.validate_shape()
    except (TypeError, ValueError):
        return json.dumps({"status": "error", "reason": "Invalid queue request"})
    try:
        access = queue_access(root)
        snapshot = _snapshot(access, query)
        result = (
            _inspect(snapshot, query, access)
            if query.item_id
            else _page(snapshot, query, access)
        )
        if access != queue_access(root):
            raise PermissionError
        return result
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        return json.dumps({"status": "unavailable"})


class QueueCommand(StrEnum):
    RESPOND = "respond"


class _Import(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    command: QueueCommand
    project: DecisionDigest
    item_id: DecisionDigest
    request_id: DecisionId
    revision: DecisionDigest

    def submit(self, db: sqlite3.Connection, root: Path, pipeline: str) -> str:
        saved = stored_decision(db, self.request_id)
        if not saved or saved[0].pipeline != pipeline:
            raise PermissionError
        item = review_item(*saved)
        if self.project != item.project or self.item_id != item.item_id:
            raise PermissionError
        if self.revision != item.revision or item.next_action != NextAction.SUBMIT:
            return json.dumps({"status": "stale"})
        command = DecisionCommand(
            command=DecisionOperation.SUBMIT,
            request_id=self.request_id,
            subject=saved[0].subject,
        )
        return process_decision(db, root, pipeline, command)


def respond_to_queue(root: Path, pipeline: str, data: str) -> str:
    try:
        request = _Import.model_validate_json(data)
        access = queue_access(root, importing=True)
        if request.project not in access.imports:
            raise PermissionError
        project = authorized_root(access, request.project)
        if not runtime_database_location(project, RuntimeDatabase.EXPERIENCE).is_file():
            raise PermissionError
        with decision_transaction(project) as db:
            result = request.submit(db, project, pipeline)
            # AI: Revocation while obtaining the host response aborts its import.
            if access != queue_access(root, importing=True):
                raise PermissionError
        return result
    except (ValueError, OSError, RuntimeError, sqlite3.Error):
        return json.dumps({"status": "unavailable"})
