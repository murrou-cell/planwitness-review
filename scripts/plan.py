#!/usr/bin/env python3
"""Find every stack in a repository and write one plan JSON per stack. Never applies.

Runs terraform init and plan with your own credentials, so use it only on code you trust.
"""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "reviewer"))
import discover  # noqa: E402


def terraform(directory, env, *args):
    result = subprocess.run(["terraform", f"-chdir={directory}", *args], env=env, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    return result.stdout


def plan(repository, out, env=None, only=None, refresh=True):
    """Write <out>/<stack>.json for every stack, or those in only; return the stacks that could not be planned."""
    found = discover.stacks(repository)
    if not found:
        sys.exit("no Terraform stacks found")
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.json"):
        old.unlink()
    failed = []
    for name in discover.ordered(found):
        if only is not None and name not in only:
            continue
        print(f"planning {name}", file=sys.stderr)
        try:
            terraform(found[name], env, "init", "-input=false")
            plan_file = out / f"{name}.tfplan"
            terraform(found[name], env, "plan", "-input=false", "-lock=false", f"-out={plan_file}", f"-refresh={str(refresh).lower()}")
            (out / f"{name}.json").write_text(terraform(found[name], env, "show", "-json", str(plan_file)))
            plan_file.unlink()
        except RuntimeError as error:
            failed.append(f"{name}: {str(error).splitlines()[0]}")
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repository")
    parser.add_argument("--out", default="out/plans")
    args = parser.parse_args()
    failed = plan(args.repository, args.out)
    if failed:
        sys.exit("could not plan:\n" + "\n".join(failed))
