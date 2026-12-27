"""Set CORTEX_RECOVERY_STUDY=1 for the bounded comparison and real stdio cases."""

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.helpers.runtime_protocol import call_runtime, connect_runtime
from tests.workflows.recovery_observer import Observer
from tests.workflows.recovery_trial import (
    Difference,
    Event,
    Fault,
    State,
    Trace,
    WorkerState,
    events,
    explore,
    predict_step,
    replay,
)
from tests.workflows.scenarios import Call, Workflow, run_workflow
from tests.workflows.test_commit_wf import candidate, checks

_START = (Event.CLAIM, Event.START)
_RETRY = (*_START, Event.TIMEOUT, Event.LOSE_OWNER, Event.ADOPT, Event.RETRY)
_GREEN = (*_START, Event.FINISH, Event.PREPARE, Event.COMMIT)
_CONTROLS = {
    Fault.FOREIGN: (*_START, Event.FOREIGN),
    Fault.OLD: (*_RETRY, Event.OLD),
    Fault.MISSING_PHASE: (*_START, Event.FINISH, Event.NO_PREFLIGHT, Event.COMMIT),
}


def test_recovery_model_distinguishes_replay_and_retry() -> None:
    state = State()
    for event in (
        *_RETRY,
        Event.OLD,
        Event.FOREIGN,
        Event.FINISH,
        Event.LOSE_REPLY,
        Event.REPLAY,
    ):
        assert event in events(state)
        state = predict_step(state, event)

    assert state == State(owner="B", worker=WorkerState.FINISHED, attempt=2, receipt=2)
    assert Event.RETRY not in events(state)


async def test_recovery_model_reports_both_search_bounds() -> None:
    async def identical(state: State, event: Event, fault: Fault) -> State:
        assert fault == Fault.NONE
        return predict_step(state, event)

    limited = await explore(identical, limit=1)
    shallow = await explore(identical, depth=1)

    assert limited.capped and limited.states == 1
    assert not shallow.capped and shallow.frontier == 1 and shallow.depth == 1


async def _check_replay(root: Path, difference: Difference, fault: Fault) -> None:
    for number in range(2):
        fixture = root / str(number)
        fixture.mkdir()
        observe = Observer.from_run(fixture).observe
        assert await replay(difference.trace, observe, fault) == difference


def _specific_failure(result: Difference, fault: Fault) -> None:
    assert result.trace == _CONTROLS[fault]
    expected = result.expected
    if fault == Fault.MISSING_PHASE:
        assert result.observed == expected.model_copy(update={"commits": 1})
    else:
        assert not expected.receipt and expected.worker == WorkerState.RUNNING
        assert result.observed == expected.model_copy(
            update={"receipt": 1, "worker": WorkerState.FINISHED}
        )


class TestRecoveryTrial:
    # AI: this is a one-off measurement. Normal test collection adds no skipped study.
    __test__ = os.environ.get("CORTEX_RECOVERY_STUDY") == "1"

    async def test_state_space(
        self, tmp_path: Path, record_property: Callable[[str, str], None]
    ) -> None:
        observer = Observer.from_run(tmp_path)
        result = await explore(observer.observe)

        record_property("exploration", result.model_dump_json())
        if result.first:
            await _check_replay(tmp_path, result.first, Fault.NONE)
        assert result.first is None, result.first
        assert set(result.transitions) == set(Event)
        assert not result.capped and result.depth <= 8 and result.states <= 5000

    @pytest.mark.parametrize("fault", list(_CONTROLS))
    async def test_control(
        self, tmp_path: Path, fault: Fault, record_property: Callable[[str, str], None]
    ) -> None:
        observer = Observer.from_run(tmp_path)
        result = await explore(observer.observe, fault)

        record_property(fault.value, result.model_dump_json())
        assert result.first is not None
        _specific_failure(result.first, fault)
        assert await replay(result.first.trace, observer.observe) is None
        await _check_replay(tmp_path, result.first, fault)

    async def test_named_traces(self, tmp_path: Path) -> None:
        observe = Observer.from_run(tmp_path).observe
        traces: tuple[Trace, ...] = (
            (Event.CLAIM, Event.COMPETE, Event.START, Event.FOREIGN, Event.FINISH),
            (*_RETRY, Event.FOREIGN, Event.FINISH),
            (*_RETRY, Event.OLD, Event.FINISH),
            (*_GREEN, Event.LOSE_REPLY, Event.REPLAY, Event.COMMIT),
            (*_START, Event.FINISH, Event.PREPARE, Event.DRIFT, Event.COMMIT),
        )
        for trace in traces:
            assert await replay(trace, observe) is None
        for missing in (Event.NO_PREFLIGHT, Event.NO_DOCS, Event.NO_CANDIDATE):
            trace = (*_START, Event.FINISH, missing, Event.COMMIT)
            assert await replay(trace, observe) is None
            result = await replay(trace, observe, Fault.MISSING_PHASE)
            assert (
                result and result.observed.commits == 1 and result.expected.commits == 0
            )

    def test_lost_cleanup_reply(self) -> None:
        finished = checks("tree-a", {"commit_sha": "local", "committed_tree": "tree-a"})
        lost = Call(
            phase="Cleanup", prompt="Verify the local commit", interrupt="lost reply"
        )

        trace = run_workflow(
            Workflow.COMMIT,
            candidate("tree-a"),
            finished,
            lost,
            expected={"commit": "local@tree-a"},
        )

        assert (
            trace.outcome["success"] is True
            and trace.outcome["cleanup_error"] == "lost reply"
        )

    @pytest.mark.integration
    @pytest.mark.timeout(90)
    async def test_stdio_result_replay(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root = tmp_path.resolve() / "example"
        root.mkdir()
        _ = (root / "pyproject.toml").write_text("# Local fixture\n")
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "local-state"))
        async with connect_runtime(root, "replay") as session:

            async def handoff(operation: str, **fields: object) -> dict[str, object]:
                return await call_runtime(
                    session,
                    "pipeline_handoff",
                    pipeline="implement",
                    operation=operation,
                    **fields,
                )

            data = {"status": "passed", "selected_step": "inert"}
            _ = await handoff("init")
            original = await handoff("write", phase="select", data=data)
            before = await handoff("read_log")

            for _ in range(2):
                recovered = await handoff("replay_result", phase="select", data=data)
                # BELIEF: exact replays return the original publication receipt.
                assert recovered.get("status") == "exact", recovered
                assert recovered["receipt"] == original["receipt"]
            assert before == await handoff("read_log")
