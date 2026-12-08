"""Balance reviewed Swift test durations with an explicit exclusive queue."""

from dataclasses import dataclass

from cortex.config.swift_parallel_config import SwiftParallelConfig


@dataclass(frozen=True)
class SwiftPartitionLanes:
    exclusive: frozenset[str]
    workers: tuple[frozenset[str], ...]


_NO_EXCLUSIVE: frozenset[str] = frozenset()


def partition_swift_ids(
    ids: frozenset[str],
    policy: SwiftParallelConfig,
    always_exclusive: frozenset[str] = _NO_EXCLUSIVE,
) -> SwiftPartitionLanes:
    durations = policy.isolated_durations()
    isolated = ids.intersection(durations) - always_exclusive
    timed = [(durations[case], case) for case in isolated]
    if len(timed) < 2:
        return SwiftPartitionLanes(exclusive=ids, workers=())
    lanes: list[set[str]] = [set() for _ in range(min(policy.workers, len(timed)))]
    loads = [0.0] * len(lanes)
    for seconds, case in sorted(timed, key=lambda item: (-item[0], item[1])):
        index = min(
            range(len(lanes)), key=lambda lane: (loads[lane], len(lanes[lane]), lane)
        )
        lanes[index].add(case)
        loads[index] += seconds
    return SwiftPartitionLanes(
        exclusive=ids - isolated,
        workers=tuple(frozenset(lane) for lane in lanes),
    )
