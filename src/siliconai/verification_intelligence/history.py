"""Simulated regression history for one design (D4; docs/experiments.md §13).

For a design:

1. Generate the suite and testbench (``tbgen``). Run every test on the clean design 3 times:
   the golden trace must be identical each time (otherwise the test is dropped as
   nondeterministic), and the median wall time is the test's cost.
2. Measure per-test line coverage on the clean design (Verilator).
3. Find mutation sites (``mutate``). A site is valid if its single-site mutant compiles in
   Icarus.
4. Plan commits with a seeded RNG:
   - ``n_buggy`` buggy commits use valid sites **without replacement**: 1 site with
     probability 0.8, 2 non-overlapping sites otherwise;
   - ``n_clean`` clean commits "touch" 1-2 lines that hold mutation sites but change
     nothing.
   Commit order is shuffled.
5. Run the whole suite on every buggy commit. A test fails if its trace differs from the
   golden trace, it times out, or the simulator errors. Clean commits are not re-simulated: the
   design is unchanged, so every test passes.

Everything here is a *simulated* history (``history_origin = simulated_mutation``). Labels
come from real simulations of real mutants, but the commits are not real changes.
"""

from __future__ import annotations

import json
import random
import shutil
import statistics
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from siliconai.verification_intelligence import mutate, sim
from siliconai.verification_intelligence.tbgen import (
    TestSpec,
    ports_of,
    suite,
    testbench,
    used_modules,
)

P_DOUBLE = 0.2
GOLDEN_REPEATS = 3


@dataclass
class DesignSpec:
    name: str
    group: str
    origin: str  # "handwritten" | "generated" | "orfs"
    top: str
    files: dict[str, str]  # file name -> text, in compilation order
    includes: dict[str, str] = field(default_factory=dict)  # include-only files

    @property
    def sources(self) -> list[str]:
        return list(self.files)


@dataclass
class Commit:
    index: int
    kind: str  # "buggy" | "clean"
    sites: list[str] = field(default_factory=list)
    changed: list[list] = field(default_factory=list)  # [[file, line], ...]


def _stage(spec: DesignSpec, work: Path, texts: dict[str, str] | None = None) -> None:
    work.mkdir(parents=True, exist_ok=True)
    for name, text in {**spec.includes, **(texts or spec.files)}.items():
        (work / name).write_text(text)


def _golden(spec: DesignSpec, tests: list[TestSpec], work: Path, tb: str):
    _stage(spec, work)
    (work / sim.TB_FILE).write_text(tb)
    if not sim.compile_icarus(work, spec.sources):
        raise RuntimeError(f"{spec.name}: clean design does not compile in Icarus")
    golden, cost, dropped = {}, {}, []
    for t in tests:
        runs = [sim.run_test(work, t, None, timeout_s=300) for _ in range(GOLDEN_REPEATS)]
        digests = {r.digest for r in runs}
        if any(r.outcome != "pass" for r in runs) or len(digests) != 1:
            dropped.append(t.name)
            continue
        golden[t.name] = runs[0].digest
        cost[t.name] = statistics.median(r.wall_s for r in runs)
    return golden, cost, dropped


def _coverage(spec: DesignSpec, tests: list[TestSpec], work: Path, tb: str):
    _stage(spec, work)
    (work / sim.TB_FILE).write_text(tb)
    if not sim.build_coverage(work, spec.sources):
        return None, None
    files = set(spec.files)
    covered, points = {}, {}
    for t in tests:
        res = sim.run_coverage(work, t, files)
        if res is None:
            return None, None
        covered[t.name] = {f: sorted(ln for ln, h in v.items() if h > 0) for f, v in res.items()}
        for f, v in res.items():
            points.setdefault(f, set()).update(v)
    return covered, {f: sorted(v) for f, v in points.items()}


def _valid_sites(
    spec: DesignSpec, work: Path, tb: str, modules: set[str]
) -> tuple[list[mutate.Site], int]:
    sites = [s for f, t in spec.files.items() for s in mutate.find_sites(f, t, modules)]
    valid = []
    for i, s in enumerate(sites):
        d = work / f"site{i}"
        _stage(spec, d, mutate.apply(spec.files, [s]))
        (d / sim.TB_FILE).write_text(tb)
        if sim.compile_icarus(d, spec.sources, timeout_s=60):
            valid.append(s)
        shutil.rmtree(d, ignore_errors=True)
    return valid, len(sites) - len(valid)


def plan_commits(sites: list[mutate.Site], n_buggy: int, n_clean: int, seed: int) -> list[Commit]:
    rng = random.Random(seed)  # noqa: S311 (simulated history, not crypto)
    pool = list(sites)
    rng.shuffle(pool)
    commits: list[Commit] = []
    while pool and sum(c.kind == "buggy" for c in commits) < n_buggy:
        first = pool.pop()
        chosen = [first]
        if pool and rng.random() < P_DOUBLE:
            other = next((s for s in pool if not mutate.overlap(s, first)), None)
            if other is not None:
                pool.remove(other)
                chosen.append(other)
        commits.append(
            Commit(-1, "buggy", [s.id for s in chosen], [[s.file, s.line] for s in chosen])
        )
    lines = sorted({(s.file, s.line) for s in sites})
    for _ in range(n_clean):
        touched = rng.sample(lines, k=min(len(lines), rng.choice([1, 2])))
        commits.append(Commit(-1, "clean", [], [list(t) for t in touched]))
    rng.shuffle(commits)
    for i, c in enumerate(commits):
        c.index = i
    return commits


def _run_commit(args) -> list[dict]:
    spec_files, includes, sources, tb, sites, tests, golden, cost, work, commit = args
    texts = mutate.apply(spec_files, sites)
    work.mkdir(parents=True, exist_ok=True)
    for name, text in {**includes, **texts}.items():
        (work / name).write_text(text)
    (work / sim.TB_FILE).write_text(tb)
    rows = []
    if not sim.compile_icarus(work, sources, timeout_s=120):
        outcome = {t.name: ("build_error", 0.0) for t in tests}
    else:
        outcome = {}
        for t in tests:
            r = sim.run_test(work, t, golden[t.name], timeout_s=max(5.0, 20 * cost[t.name]))
            outcome[t.name] = (r.outcome, round(r.wall_s, 4))
    shutil.rmtree(work, ignore_errors=True)
    for t in tests:
        rows.append(
            {
                "commit": commit.index,
                "test": t.name,
                "outcome": outcome[t.name][0],
                "wall_s": outcome[t.name][1],
            }
        )
    return rows


def collect(
    spec: DesignSpec,
    work: Path,
    n_buggy: int,
    n_clean: int,
    seed: int,
    min_sites: int,
    workers: int = 4,
) -> dict:
    """Build one design's history. Returns a JSON-serialisable dict (see module docstring)."""
    work.mkdir(parents=True, exist_ok=True)
    src_paths = [work / "probe" / n for n in spec.files]
    _stage(spec, work / "probe")
    ports = ports_of(src_paths, spec.top)
    modules = used_modules(src_paths, spec.top)
    tests = suite(ports)
    tb = testbench(spec.top, ports)
    golden, cost, dropped = _golden(spec, tests, work / "golden", tb)
    tests = [t for t in tests if t.name in golden]
    covered, points = _coverage(spec, tests, work / "coverage", tb)
    sites, invalid = _valid_sites(spec, work / "sites", tb, modules)
    meta = {
        "design": spec.name,
        "group": spec.group,
        "origin": spec.origin,
        "top": spec.top,
        "modules": sorted(modules),
        "history_origin": "simulated_mutation",
        "tests": [t.to_dict() for t in tests],
        "dropped_tests": dropped,
        "cost_s": cost,
        "coverage": covered,
        "coverage_points": points,
        "n_sites_valid": len(sites),
        "n_sites_invalid": invalid,
        "sites": [s.to_dict() for s in sites],
    }
    if covered is None:
        return {**meta, "status": "excluded", "reason": "coverage build failed"}
    if len(sites) < min_sites:
        return {**meta, "status": "excluded", "reason": f"fewer than {min_sites} valid sites"}
    commits = plan_commits(sites, n_buggy, n_clean, seed)
    by_id = {s.id: s for s in sites}
    jobs = [
        (
            spec.files,
            spec.includes,
            spec.sources,
            tb,
            [by_id[i] for i in c.sites],
            tests,
            golden,
            cost,
            work / f"c{c.index}",
            c,
        )
        for c in commits
        if c.kind == "buggy"
    ]
    rows: list[dict] = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for r in ex.map(_run_commit, jobs):
            rows.extend(r)
    for c in commits:
        if c.kind == "clean":
            rows.extend(
                {"commit": c.index, "test": t.name, "outcome": "pass", "wall_s": cost[t.name]}
                for t in tests
            )
    rows.sort(key=lambda r: (r["commit"], r["test"]))
    return {
        **meta,
        "status": "ok",
        "commits": [c.__dict__ for c in commits],
        "results": rows,
    }


def save(record: dict, path: Path) -> None:
    path.write_text(json.dumps(record, sort_keys=True) + "\n")
