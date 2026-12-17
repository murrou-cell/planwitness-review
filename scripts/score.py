#!/usr/bin/env python3
"""Let the AI review each scenario and compare its answer with the expected one.

scripts/score.py                    all scenarios
scripts/score.py 01-tags 04-rename  only these
scripts/score.py --no-deploy 08-rename-parameter

Needs the plans from scripts/run.py and a logged in `claude` command. Every review uses your AI quota.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import review  # noqa: E402
import run  # noqa: E402

REPORTS = ROOT / "out" / "score"
DOC_SITES = ["docs.aws.amazon.com", "developer.hashicorp.com"]


def prepare(name, folder, no_deploy):
    """Copy what the AI may see, away from the expected answers."""
    shutil.copytree(ROOT / "out" / name / "github", folder / "github")
    shutil.copytree(ROOT / "out" / name / "plans", folder / "plans")
    shutil.copytree(run.before_folder(run.variant_of(name)), folder / "before")
    if no_deploy:
        shutil.rmtree(folder / "github" / "shop-api" / ".github")
        shutil.rmtree(folder / "github" / "shop-api" / "deploy")


def answer_in(report):
    """Pick the verdict, data loss and apps out of the report."""
    report = report.split("\nRejected finding")[0]
    verdict = re.search(r"^Verdict: (.*)$", report, re.M)
    data_loss = re.search(r"^Data loss: (.*)$", report, re.M)
    apps = set()
    for names in re.findall(r"^  apps: (.*)$", report, re.M):
        if names != "-":
            apps.update(names.split(", "))
    return {"verdict": verdict[1].lower() if verdict else "no report",
            "data_loss": data_loss[1] if data_loss else "no report",
            "apps": sorted(apps)}


def score(name, no_deploy, provider, model):
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        prepare(name, folder, no_deploy)
        try:
            report = review.ask_ai(folder, ["shop-deploy"], DOC_SITES, provider, model)
        except (review.ReviewError, subprocess.TimeoutExpired) as error:
            report = str(error)
    (REPORTS / f"{name}.report.txt").write_text(report)

    expected = json.loads((ROOT / "scenarios" / name / "scenario.json").read_text())["expected"]
    expected["apps"] = sorted(expected["apps"])
    return name, expected, answer_in(report)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scenarios", nargs="*", help="scenario names; all if none given")
    parser.add_argument("--no-deploy", action="store_true", help="hide the shop-api deployment files")
    parser.add_argument("--provider", default="claude-code", choices=["claude-code", "anthropic", "openai"])
    parser.add_argument("--model", help="model name for --provider anthropic or openai")
    parser.add_argument("--jobs", type=int, default=1, help="reviews at the same time; more than one can time out on a slow model server")
    options = parser.parse_args()
    if options.provider == "openai" and not options.model:
        parser.error("--provider openai needs --model")

    names = options.scenarios or sorted(path.name for path in (ROOT / "scenarios").iterdir())
    missing = [name for name in names if not (ROOT / "out" / name / "plans").is_dir()]
    if missing:
        parser.error(f"no plans for {', '.join(missing)}; run scripts/run.py first")

    REPORTS.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(options.jobs) as pool:
        results = list(pool.map(lambda name: score(name, options.no_deploy, options.provider, options.model), names))

    passed = 0
    for name, expected, got in results:
        ok = expected == got
        passed += ok
        print(f"{'PASS' if ok else 'MISS'}  {name}")
        if not ok:
            print(f"      expected {expected}\n      got      {got}")
    print(f"{passed} of {len(results)} match. Reports: {REPORTS}")


if __name__ == "__main__":
    main()
