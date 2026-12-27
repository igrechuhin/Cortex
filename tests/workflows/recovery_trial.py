"""Finite recovery experiment. No production gate loads this model."""

from collections import Counter, deque
from collections.abc import Awaitable, Callable, Iterator
from enum import StrEnum, auto

from pydantic import BaseModel, Field


class Event(StrEnum):
    CLAIM = auto()
    COMPETE = auto()
    START = auto()
    LOSE_OWNER = auto()
    TIMEOUT = auto()
    EXPIRE = auto()
    ADOPT = auto()
    RETRY = auto()
    FINISH = auto()
    FOREIGN = auto()
    OLD = auto()
    LOSE_REPLY = auto()
    REPLAY = auto()
    PREPARE = auto()
    NO_PREFLIGHT = auto()
    NO_DOCS = auto()
    NO_CANDIDATE = auto()
    DRIFT = auto()
    COMMIT = auto()


class Fault(StrEnum):
    NONE = auto()
    FOREIGN = auto()
    OLD = auto()
    MISSING_PHASE = auto()


class WorkerState(StrEnum):
    IDLE = auto()
    RUNNING = auto()
    STOPPED = auto()
    FINISHED = auto()


class State(BaseModel, frozen=True):
    owner: str = ""
    owner_lost: bool = False
    worker: WorkerState = WorkerState.IDLE
    expired: bool = False
    attempt: int = 0
    receipt: int = 0
    reply_lost: bool = False
    phases: frozenset[str] = frozenset()
    changed: bool = False
    commits: int = 0


REQUIRED = frozenset[str](("preflight", "docs", "candidate"))
PREPARATIONS: dict[Event, frozenset[str]] = {
    Event.PREPARE: REQUIRED,
    Event.NO_PREFLIGHT: REQUIRED.difference(("preflight",)),
    Event.NO_DOCS: REQUIRED.difference(("docs",)),
    Event.NO_CANDIDATE: REQUIRED.difference(("candidate",)),
}
Trace = tuple[Event, ...]
Observe = Callable[[State, Event, Fault], Awaitable[State]]


def _active_events(state: State) -> Iterator[Event]:
    if state.worker == WorkerState.RUNNING:
        if not state.owner_lost and not state.expired:
            yield Event.FINISH
        yield Event.FOREIGN
        if state.attempt == 2:
            yield Event.OLD
        yield Event.TIMEOUT
    if state.attempt == 1 and state.owner == "A":
        if not state.owner_lost:
            yield Event.LOSE_OWNER
        if not state.expired:
            yield Event.EXPIRE
        yield Event.ADOPT
    if state.owner == "B" and state.attempt == 1:
        yield Event.RETRY


def events(state: State) -> Iterator[Event]:
    """Generate meaningful requests, including denials and duplicate effects."""
    if not state.owner:
        yield Event.CLAIM
    elif state.worker == WorkerState.IDLE:
        yield Event.COMPETE
        yield Event.START
    elif state.worker != WorkerState.FINISHED:
        yield from _active_events(state)
    else:
        if not state.reply_lost:
            yield Event.LOSE_REPLY
        yield Event.REPLAY
        if not state.phases:
            yield from PREPARATIONS
        if not state.changed:
            yield Event.DRIFT
        yield Event.COMMIT


def predict_step(state: State, event: Event) -> State:
    """The specification has no implementation imports. A refusal preserves state."""
    match event:
        case Event.CLAIM:
            return State(owner="A")
        case Event.START | Event.RETRY:
            return state.model_copy(
                update={"worker": WorkerState.RUNNING, "attempt": state.attempt + 1}
            )
        case Event.LOSE_OWNER:
            return state.model_copy(update={"owner_lost": True})
        case Event.TIMEOUT:
            return state.model_copy(update={"worker": WorkerState.STOPPED})
        case Event.EXPIRE:
            return state.model_copy(update={"expired": True})
        case Event.ADOPT if (
            state.owner_lost
            and not state.expired
            and state.worker == WorkerState.STOPPED
        ):
            return state.model_copy(update={"owner": "B", "owner_lost": False})
        case Event.FINISH:
            return state.model_copy(
                update={"worker": WorkerState.FINISHED, "receipt": state.attempt}
            )
        case _:
            return _predict_terminal(state, event)


def _predict_terminal(state: State, event: Event) -> State:
    match event:
        case Event.LOSE_REPLY | Event.REPLAY:
            return state.model_copy(update={"reply_lost": event == Event.LOSE_REPLY})
        case Event.DRIFT:
            return state.model_copy(update={"changed": True})
        case Event.COMMIT if (
            state.phases == REQUIRED and not state.changed and not state.commits
        ):
            return state.model_copy(update={"commits": 1})
        case _:
            return state.model_copy(
                update={"phases": PREPARATIONS.get(event, state.phases)}
            )


class Difference(BaseModel, frozen=True):
    trace: Trace
    expected: State
    observed: State


class Search(BaseModel):
    states: int = 1
    depth: int = 0
    frontier: int = 0
    capped: bool = False
    transitions: Counter[Event] = Field(default_factory=Counter[Event])
    first: Difference | None = None


async def explore(
    observe: Observe, fault: Fault = Fault.NONE, depth: int = 8, limit: int = 5000
) -> Search:
    queue: deque[tuple[State, Trace]] = deque([(State(), ())])
    reached = {State()}
    result = Search()
    while queue:
        state, prefix = queue.popleft()
        result.depth = len(prefix)
        if len(prefix) == depth:
            result.frontier += 1
            continue
        for event in events(state):
            result.transitions[event] += 1
            expected = predict_step(state, event)
            observed = await observe(state, event, fault)
            trace = (*prefix, event)
            if observed != expected:
                result.first = Difference(
                    trace=trace, expected=expected, observed=observed
                )
                return result
            if expected not in reached:
                if len(reached) == limit:
                    result.capped = True
                    return result
                reached.add(expected)
                result.states += 1
                queue.append((expected, trace))
    return result


async def replay(
    trace: Trace, observe: Observe, fault: Fault = Fault.NONE
) -> Difference | None:
    state = State()
    for index, event in enumerate(trace):
        assert event in events(state)
        expected = predict_step(state, event)
        state = await observe(state, event, fault)
        if state != expected:
            return Difference(
                trace=trace[: index + 1], expected=expected, observed=state
            )
    return None
