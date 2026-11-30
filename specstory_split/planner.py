"""Choosing where to cut: fewest parts, as even as possible."""
import itertools

from . import Refused, transcript


def _prefix(t, subagent_sizes: dict[str, int]) -> list[int]:
    weights = [len(line) + 1 if r.get("uuid") else 0 for line, r in zip(t.lines, t.records)]
    for agent, size in subagent_sizes.items():
        weights[transcript.owner_line(t, agent)] += size
    return [0, *itertools.accumulate(weights)]


def part_sizes(t, subagent_sizes: dict[str, int], total: int, cuts: list[int]) -> list[float]:
    prefix = _prefix(t, subagent_sizes)
    edges = [0, *cuts, len(t.lines)]
    return [total * (prefix[b] - prefix[a]) / prefix[-1] for a, b in zip(edges, edges[1:])]


def plan_cuts(t, subagent_sizes: dict[str, int], total: int, cfg) -> list[int]:
    prefix = _prefix(t, subagent_sizes)
    scale = total / prefix[-1]

    safe = [i for i in transcript.boundaries(t) if transcript.cut_problem(t, i) is None]
    edges = [0, *safe, len(t.lines)]

    def size(a, b):
        return (prefix[edges[b]] - prefix[edges[a]]) * scale

    # best[j] = (largest part, cuts) for covering edges[0..j] with the current number of parts
    last = len(edges) - 1
    best = {j: (size(0, j), []) for j in range(1, last + 1)}
    options = []  # one (largest part, cuts) per part count, from 2 upwards
    for parts in range(2, last + 1):
        best = {j: min((max(best[i][0], size(i, j)), best[i][1] + [edges[i]]) for i in best if i < j)
                for j in range(parts, last + 1)}
        options.append(best[last])

    for line in (cfg.warn_bytes, cfg.split_bytes):
        for largest, cuts in options:
            if largest < line:
                return cuts
    if not options:
        raise Refused(f"no safe place to cut (no usable compaction point in a {total / 1e6:.1f} MB session)")
    smallest = min(largest for largest, _ in options)
    raise Refused(f"no safe cut: the largest part would still be {smallest / 1e6:.1f} MB, "
                  f"and the split line is {cfg.split_bytes / 1e6:.1f} MB")
