#!/usr/bin/env python3
"""Apply the base stacks to a local AWS mock, lay a scenario on top, plan it and list the changes."""
import contextlib
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKERS = 3
STATE_FILES = ("terraform.tfstate", ".terraform.lock.hcl")
sys.path[:0] = [str(ROOT / "reviewer"), str(ROOT / "scripts")]
import changes  # noqa: E402
import discover  # noqa: E402
import plan  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def fingerprint(work):
    """Changes when any Terraform file of the base does."""
    parts = [f"{f.relative_to(work)}\n{f.read_text()}" for f in sorted(work.rglob("*.tf"))
             if ".terraform" not in f.parts]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def apply_and_save(work, env, saved):
    """Apply the base stacks and keep their state, so later runs can skip this slow step."""
    shutil.rmtree(saved, ignore_errors=True)
    for stack in discover.ordered(discover.stacks(work)):
        plan.terraform(work / stack, env, "init", "-input=false")
        plan.terraform(work / stack, env, "apply", "-auto-approve", "-input=false")
        # Plans later skip refresh, so the saved state has to be a refreshed one.
        plan.terraform(work / stack, env, "apply", "-refresh-only", "-auto-approve", "-input=false")
        (saved / stack).mkdir(parents=True)
        for name in STATE_FILES:
            shutil.copy(work / stack / name, saved / stack / name)


@contextlib.contextmanager
def base_infrastructure(variant=""):
    """Start the mock and give a copy of the base stacks their state, applying them only if they changed."""
    cache = ROOT / ".plugin-cache"
    cache.mkdir(exist_ok=True)
    port = free_port()
    env = {**os.environ, "TF_VAR_aws_endpoint": f"http://127.0.0.1:{port}", "TF_PLUGIN_CACHE_DIR": str(cache),
           "TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE": "1", "TF_IN_AUTOMATION": "1"}
    moto = subprocess.Popen([str(ROOT / ".venv/bin/moto_server"), "-H", "127.0.0.1", "-p", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "base"
            shutil.copytree(ROOT / "github" / "shop-infra", work, ignore=shutil.ignore_patterns(".terraform*", "*.tfstate*"))
            if variant:
                shutil.copytree(ROOT / "bases" / variant, work, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns("apps"))
            key = fingerprint(work)
            saved = ROOT / "out" / "states" / (variant or "shop")
            if (saved / "key").is_file() and (saved / "key").read_text() == key:
                shutil.copytree(saved, work, dirs_exist_ok=True, ignore=shutil.ignore_patterns("key"))
            else:
                apply_and_save(work, env, saved)
                (saved / "key").write_text(key)
            yield work, env, key
    finally:
        moto.terminate()
        moto.wait()


def plan_all(repository, out, env, only=None):
    shutil.rmtree(out, ignore_errors=True)
    failed = plan.plan(repository, out, env, only, refresh=False)
    if failed:
        sys.exit("\n".join(failed))
    return out


def variant_of(scenario):
    """The base a scenario starts from, a folder under bases/; empty for the plain shop."""
    return json.loads((ROOT / "scenarios" / scenario / "scenario.json").read_text()).get("base", "")


def before_folder(variant):
    return ROOT / "out" / (f"before-{variant}" if variant else "before")


def run(scenario, base, env, before):
    work = base.parent / scenario
    shutil.copytree(base, work, symlinks=True)
    shutil.copytree(ROOT / "scenarios" / scenario, work, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("scenario.json", "apps"))
    out = ROOT / "out" / scenario
    shutil.rmtree(out / "github", ignore_errors=True)
    ignore = shutil.ignore_patterns(".terraform*", "*.tfstate*")
    shutil.copytree(ROOT / "github", out / "github", ignore=ignore)
    shutil.copytree(work, out / "github" / "shop-infra", dirs_exist_ok=True, ignore=ignore)
    # A base and a scenario can also change application code, under apps/<repository>.
    folders = [ROOT / "scenarios" / scenario / "apps"]
    if variant_of(scenario):
        folders.insert(0, ROOT / "bases" / variant_of(scenario) / "apps")
    for changed_apps in folders:
        if changed_apps.is_dir():
            shutil.copytree(changed_apps, out / "github", dirs_exist_ok=True)
    # Nothing is applied, so a stack with unchanged files plans exactly as the base did.
    edited = {"__".join(f.relative_to(ROOT / "scenarios" / scenario).parts[:-1])
              for f in (ROOT / "scenarios" / scenario).rglob("*.tf")}
    plan_all(work, out / "plans", env, only=edited)
    for unchanged in before_folder(variant_of(scenario)).glob("*.json"):
        if unchanged.stem not in edited:
            shutil.copy(unchanged, out / "plans")
    print(f"planned {scenario}", file=sys.stderr, flush=True)
    return changes.get_changes(changes.load(out / "plans"), before, out / "github", ["shop-deploy"])


if __name__ == "__main__":
    names = sys.argv[1:] or sorted(p.name for p in (ROOT / "scenarios").iterdir())
    unknown = [n for n in names if not (ROOT / "scenarios" / n / "scenario.json").is_file()]
    if unknown:
        sys.exit(f"unknown scenario: {', '.join(unknown)}")
    def run_variant(variant):
        chosen = [name for name in names if variant_of(name) == variant]
        with base_infrastructure(variant) as (base, env, key):
            folder = before_folder(variant)
            if not ((folder / ".key").is_file() and (folder / ".key").read_text() == key):
                plan_all(base, folder, env)
                (folder / ".key").write_text(key)
            before = changes.load(folder)
            # Scenarios only read the mock, so several can be planned at once.
            with ThreadPoolExecutor(WORKERS) as pool:
                results = pool.map(lambda name: run(name, base, env, before), chosen)
                return [f"=== {name}\n{changes.as_text(result)}" for name, result in zip(chosen, results)]

    variants = sorted({variant_of(n) for n in names})
    # Each variant has its own mock; two at a time keeps a small laptop responsive.
    with ThreadPoolExecutor(2) as pool:
        for texts in pool.map(run_variant, variants):
            print("\n".join(texts), flush=True)
