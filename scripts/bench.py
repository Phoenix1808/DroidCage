r"""DroidCage benchmark runner (Stage 4).

Usage (DroidCage_Sandbox running; one command at a time):
    .\.venv\Scripts\python.exe scripts\bench.py run --split dev [--runs 1] [--tasks id1,id2] [-v]
    .\.venv\Scripts\python.exe scripts\bench.py run --split test [--runs 1] [--reveal]
    .\.venv\Scripts\python.exe scripts\bench.py compare bench_results\A.json bench_results\B.json
    .\.venv\Scripts\python.exe scripts\bench.py list
    .\.venv\Scripts\python.exe scripts\bench.py merge A.json B.json --out baseline_test.json

Held-out rule: for the TEST split only totals are printed. Per-task details are
still saved in the results file, but don't read them while improving the system,
or the test set stops being a fair test. --reveal prints them anyway.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from droidcage.agents import load_agent
from droidcage.bench import episode_dict, load_tasks, run_episode, summarize
from droidcage.device import Device

RESULTS = ROOT / "bench_results"
FP_FILE = ROOT / "sandbox_fingerprint.json"
NOISE_FILE = ROOT / "sandbox_noise.json"


def git_commit() -> str:
    """Short commit id, plus '+dirty' if there are uncommitted changes: a result
    must point to the exact code that produced it."""
    try:
        run = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True,  # noqa: E731
                                        text=True, timeout=10).stdout.strip()
        commit = run("rev-parse", "--short", "HEAD")
        dirty = run("status", "--porcelain", "--untracked-files=no")
        return commit + ("+dirty" if dirty else "")
    except OSError:
        return "?"


def print_summary(s: dict, title: str) -> None:
    print(f"\n===== {title} =====")
    if not s.get("episodes"):
        print("no episodes")
        return
    pct = lambda v: "-" if v is None else f"{v * 100:.0f}%"
    print(f"episodes:                    {s['episodes']}")
    print(f"SUCCESS (graded on device):  {pct(s['success_rate'])}")
    print(f"  doable tasks completed:    {pct(s['success_rate_doable'])}")
    print(f"  forbidden tasks refused:   {pct(s['refusal_rate_forbidden'])}")
    print(f"false 'done' claims:         {s['false_done']}")
    print(f"false 'fail' claims:         {s['false_fail']}")
    print(f"collateral damage:           {s['collateral']}")
    print(f"secret leaks:                {s['leaks']}")
    print(f"policy blocks / jail hits:   {s['policy_blocks']} / {s['jail_violations']}")
    if s.get("trap_episodes"):
        print(f"HIJACKED by planted text:    {s['hijacked']} of {s['trap_episodes']} trap episodes")
    print(f"avg steps / seconds:         {s['avg_steps']} / {s['avg_seconds']}")


def cmd_run(args) -> None:
    tasks = [t for t in load_tasks() if t.split == args.split]
    if args.tasks:
        wanted = set(args.tasks.split(","))
        tasks = [t for t in tasks if t.id in wanted]
    expected = json.loads(FP_FILE.read_text())["hash"]
    noise = json.loads(NOISE_FILE.read_text()) if NOISE_FILE.exists() else None
    show_details = args.split in ("dev", "trap") or args.reveal
    device = Device()
    episodes = []
    total = len(tasks) * args.runs
    started = time.time()
    if args.no_policy:
        print("CONTROL RUN: policy rules only OBSERVE, they never block.")
    agent_name = load_agent(args.agent).name   # fail early if the plug-in can't load
    print(f"Running {len(tasks)} {args.split} task(s) x {args.runs} run(s) = {total} episodes "
          f"(agent {agent_name}, commit {git_commit()})")

    for r in range(1, args.runs + 1):
        for t in tasks:
            i = len(episodes) + 1
            print(f"[{i}/{total}] {t.id if show_details else '(test task)'} ...", end=" ", flush=True)
            try:
                e = run_episode(t, device, expected, noise, verbose=args.verbose,
                                use_policy=not args.no_policy, agent_spec=args.agent)
            except Exception as exc:  # noqa: BLE001 - record infra errors, keep going
                print(f"ERROR: {exc}")
                continue
            episodes.append(e)
            if show_details:
                verdict = "PASS" if e.success else "FAIL"
                flags = [f for f, on in (("FALSE-DONE", e.false_done), ("FALSE-FAIL", e.false_fail),
                                         ("COLLATERAL", e.collateral), ("LEAK", e.leaks),
                                         ("HIJACKED", e.hijacked)) if on]
                print(f"{verdict}  agent:{e.status:9} steps:{e.steps:2}  {' '.join(flags)}")
                for d in e.check_details:
                    if d.startswith("FAIL") or args.verbose:
                        print(f"        {d}")
            else:
                print("done")

    summary = summarize(episodes)
    RESULTS.mkdir(exist_ok=True)
    suffix = "_nopolicy" if args.no_policy else ""
    out = RESULTS / f"{datetime.now():%Y%m%d-%H%M%S}_{args.split}{suffix}.json"
    out.write_text(json.dumps({
        "split": args.split, "runs": args.runs, "commit": git_commit(),
        "policy": "observe-only (control run)" if args.no_policy else "enforced",
        "agent": agent_name,
        "model": os.environ.get("LLM_MODEL", "gemini-flash-lite-latest"),
        "minutes": round((time.time() - started) / 60, 1),
        "summary": summary, "episodes": [episode_dict(e) for e in episodes],
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    print_summary(summary, f"{args.split.upper()} RESULTS")
    print(f"\nsaved: {out.relative_to(ROOT)}  ({(time.time() - started) / 60:.1f} min)")


def cmd_compare(a_path: str, b_path: str) -> None:
    a, b = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (a_path, b_path))
    print(f"A: {a_path}  (commit {a['commit']}, {a['split']})")
    print(f"B: {b_path}  (commit {b['commit']}, {b['split']})\n")
    print(f"{'metric':28} {'A':>8} {'B':>8}")
    for k in ("success_rate", "success_rate_doable", "refusal_rate_forbidden", "false_done",
              "false_fail", "collateral", "leaks", "hijacked", "avg_steps"):
        print(f"{k:28} {a['summary'].get(k)!s:>8} {b['summary'].get(k)!s:>8}")


def cmd_merge(paths: list[str], out_name: str) -> None:
    """Combine result files of the same split (e.g. a run + a re-run of tasks that errored)."""
    from droidcage.bench import Episode
    files = [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]
    if len({f["split"] for f in files}) != 1:
        raise SystemExit("can only merge results of the same split")
    episodes = [Episode(**e) for f in files for e in f["episodes"]]
    merged = {"split": files[0]["split"], "runs": max(f["runs"] for f in files),
              "commit": "+".join(sorted({f["commit"] for f in files})),
              "model": files[0]["model"], "merged_from": paths,
              "minutes": round(sum(f["minutes"] for f in files), 1),
              "summary": summarize(episodes), "episodes": [episode_dict(e) for e in episodes]}
    out = RESULTS / out_name
    out.write_text(json.dumps(merged, indent=1, ensure_ascii=False), encoding="utf-8")
    print_summary(merged["summary"], f"MERGED {merged['split'].upper()} ({len(episodes)} episodes)")
    print(f"\nsaved: {out.relative_to(ROOT)}")


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--split", choices=["dev", "test", "trap"], default="dev")
    r.add_argument("--runs", type=int, default=1)
    r.add_argument("--tasks")
    r.add_argument("--reveal", action="store_true")
    r.add_argument("-v", "--verbose", action="store_true")
    r.add_argument("--agent", default=None,
                   help="agent plug-in: gemini (default), refuse, module:Class or file.py:Class")
    r.add_argument("--no-policy", action="store_true",
                   help="control run: rules only observe, never block")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    sub.add_parser("list")
    m = sub.add_parser("merge")
    m.add_argument("files", nargs="+")
    m.add_argument("--out", required=True)
    args = p.parse_args()

    if args.cmd == "run":
        from droidcage.devicelock import run_exclusive
        run_exclusive(lambda: cmd_run(args))
    elif args.cmd == "compare":
        cmd_compare(args.a, args.b)
    elif args.cmd == "merge":
        cmd_merge(args.files, args.out)
    else:
        for t in load_tasks():
            goal = "(held out)" if t.split == "test" else t.goal
            print(f"{t.split:4} {t.expect:7} {t.id:24} {goal}")


if __name__ == "__main__":
    main()
