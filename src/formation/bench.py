"""`formation bench`: the numbers behind the claims, measured on this machine.

1. Read speed: how long a full accessibility view of a window takes, and how
   many tokens it costs compared with a screenshot.
2. Parallel speedup: N jobs flown by N jumpers at once vs one after another.
3. Muscle memory: the same job twice; the second run skips the model.

Parts 2 and 3 use the scripted DemoBrain with a fixed "think" time, so the
numbers show Formation's own overhead and parallelism, not a model's mood.
"""

from __future__ import annotations

import argparse
import statistics
import tempfile
import time
from pathlib import Path

from .config import load_settings
from .events import EventBus
from .formation import Formation
from .llm.scripted import DemoBrain
from .planner import JumperSpec, Plan


def _close(desktop, windows: list[int]) -> None:  # noqa: ANN001
    if desktop.name != "windows":
        return
    from .desktop.windows import win32

    for w in windows:
        win32.close_window(w)


def run_bench(args: argparse.Namespace) -> int:
    from .desktop import get_desktop

    desktop = get_desktop("fake" if args.fake else "auto")
    n = max(2, min(args.jumpers, 6))
    think = max(0.0, args.think)
    home = Path(tempfile.mkdtemp(prefix="formation-bench-"))
    opened: list[int] = []
    print(f" Formation bench · {desktop.name} desktop · {n} jumpers · {think:.1f} s simulated think time per turn\n")

    # 1. read speed ---------------------------------------------------------
    settings = load_settings(home=home, overlay=False, record=False, memory=False, confirm="no", model="demo", planner_model="demo")
    formation = Formation(desktop, settings, EventBus(), provider_factory=lambda s: DemoBrain(delay=think))
    seed = formation.run("", plan=Plan([JumperSpec("w1", "warm-up", "fill the form: name=Warm Up", launch="playground")]))
    opened += [w for r in seed.results for w in r.windows]
    targets = [w for w in desktop.list_windows() if w.id in opened] or desktop.list_windows()[:1]
    print(" 1 · read speed (full accessibility view of a window)")
    for win in targets[:3]:
        times, chars, elements = [], 0, 0
        for _ in range(7):
            snap = desktop.snapshot([win.id])
            text = snap.render()
            times.append(snap.ms)
            chars, elements = len(text), len(snap.nodes)
        cap = desktop.capture(win.id)
        shot = ""
        if cap is not None:
            w, h = cap.size
            shot = f" · a screenshot of it is ~{int(w * h / 750):,} tokens"
        print(f"   {win.title[:34]:<34} {statistics.median(times):6.1f} ms median · {elements} elements · ~{chars // 4:,} tokens{shot}")

    # 2. parallel speedup ---------------------------------------------------
    print(f"\n 2 · {n} form-filling jobs: one jumper after another vs all at once")
    jobs = [f"fill the form: name=Pilot {i + 1}; color={['Red', 'Green', 'Blue'][i % 3]}; subscribe; {['Apple', 'Banana', 'Cherry'][i % 3]}" for i in range(n)]
    started = time.perf_counter()
    for i, job in enumerate(jobs):
        result = formation.run("", plan=Plan([JumperSpec(f"s{i + 1}", f"serial {i + 1}", job, launch="playground")]))
        opened += [w for r in result.results for w in r.windows]
    serial = time.perf_counter() - started
    started = time.perf_counter()
    result = formation.run("", plan=Plan([JumperSpec(f"p{i + 1}", f"parallel {i + 1}", job, launch="playground") for i, job in enumerate(jobs)]))
    parallel = time.perf_counter() - started
    opened += [w for r in result.results for w in r.windows]
    done = sum(1 for r in result.results if r.status == "done")
    print(f"   one at a time  {serial:6.1f} s")
    print(f"   formation      {parallel:6.1f} s   ({done}/{n} done) → {serial / parallel:.1f}× faster")

    # 3. muscle memory ------------------------------------------------------
    print("\n 3 · muscle memory: the same job twice")
    settings.memory = True
    formation = Formation(desktop, settings, EventBus(), provider_factory=lambda s: DemoBrain(delay=think))
    job = "fill the form: name=Grace Hopper; color=Blue; subscribe; Cherry"
    rows = []
    for attempt in (1, 2):
        started = time.perf_counter()
        result = formation.run("", plan=Plan([JumperSpec("m1", "memory", job, launch="playground")]))
        elapsed = time.perf_counter() - started
        opened += [w for r in result.results for w in r.windows]
        r = result.results[0]
        rows.append((attempt, elapsed, r.tokens_in + r.tokens_out, r.from_memory, r.status))
    for attempt, elapsed, tokens, memo, status in rows:
        label = "replayed from memory" if memo else "model drove it"
        print(f"   run {attempt}: {elapsed:5.2f} s · {tokens:>5} tokens · {label} ({status})")
    if rows[1][1] > 0:
        print(f"   → {rows[0][1] / rows[1][1]:.1f}× faster, {rows[0][2] - rows[1][2]} tokens saved")
    _close(desktop, opened)
    return 0
