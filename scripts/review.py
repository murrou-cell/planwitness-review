#!/usr/bin/env python3
"""Review a Terraform change: let the AI judge the plan against your repositories, print the report.

Plans made elsewhere (CI, Atlantis, any runner), no Terraform needed:
  scripts/review.py --repos ~/code --plans plans/ [--before base-plans/]
A branch, planned here with your own Terraform and credentials (only for code you trust):
  scripts/review.py --repos ~/code --infra my-infra --branch my-change

--repos holds one folder per repository: the Terraform one, with the change, and your apps.
--plans holds one <stack>.json per stack, made with: terraform show -json <planfile>
The AI is your Claude Code, or an API: --provider anthropic|openai [--model NAME], with the key in
ANTHROPIC_API_KEY or OPENAI_API_KEY (another server: ANTHROPIC_BASE_URL or OPENAI_BASE_URL).
Nothing is applied and nothing is written into your repositories.
Exit code: 0 safe, 1 not safe or cannot tell, 2 the review did not run.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "reviewer"))
import discover  # noqa: E402
import plan  # noqa: E402

# Never copied to the folder the AI can read.
PRIVATE = [".git", ".terraform*", "*.tfstate*", "*.tfvars", ".env*"]
TIMEOUT = 600
# OpenAI-format servers have no default: name the model.
DEFAULT_MODEL = {"anthropic": "claude-opus-5-5"}


class ReviewError(Exception):
    pass


def checkout(repository, ref, folder):
    """Put the files of one branch into a new folder, without touching the repository."""
    folder.mkdir(parents=True)
    archive = folder.with_suffix(".tar")
    done = subprocess.run(["git", "-C", str(repository), "archive", "--output", str(archive), ref],
                          capture_output=True, text=True)
    if done.returncode:
        raise ReviewError(f"cannot read {ref} from {repository}: {done.stderr.strip()}")
    shutil.unpack_archive(archive, folder, filter="data")
    archive.unlink()


def make_plans(code, out):
    failed = plan.plan(code, out)
    if failed:
        raise ReviewError("could not plan:\n" + "\n".join(failed))


def has_state(plans):
    """Without state Terraform thinks everything is new, and any change would look harmless."""
    for path in plans.glob("*.json"):
        for change in json.loads(path.read_text()).get("resource_changes", []):
            if change["mode"] == "managed" and change["change"]["actions"] != ["create"]:
                return True
    return False


def prepare(repos, infra, branch, base, folder):
    """Fill folder with: github/ (what the AI reads), plans/ (the branch) and before/ (the base)."""
    repository = repos / infra
    checkout(repository, base, folder / "base")
    checkout(repository, branch, folder / "branch")
    make_plans(folder / "base", folder / "before")
    if not has_state(folder / "before"):
        raise ReviewError("no Terraform state found for the base branch; check the backend and credentials")
    make_plans(folder / "branch", folder / "plans")

    ignore = shutil.ignore_patterns(*PRIVATE)
    shutil.copytree(repos, folder / "github", ignore=ignore, symlinks=True)
    shutil.rmtree(folder / "github" / infra)
    checkout(repository, branch, folder / "github" / infra)


def copy_plans(source, target, stacks):
    """Copy ready-made plan JSON, one file per stack, refusing anything that is not one."""
    files = sorted(source.glob("*.json")) if source.is_dir() else [source]
    if not files or not all(path.is_file() for path in files):
        raise ReviewError(f"no plan JSON found in {source}")
    target.mkdir(parents=True)
    for path in files:
        try:
            content = json.loads(path.read_text())
        except (UnicodeDecodeError, json.JSONDecodeError):
            content = None
        if not isinstance(content, dict) or "format_version" not in content:
            raise ReviewError(f"{path} is not plan JSON; make it with: terraform show -json <planfile>")
        if path.stem not in stacks:
            raise ReviewError(f"{path.name} matches no stack; name each file <stack>.json: {', '.join(sorted(stacks))}")
        shutil.copy(path, target / path.name)


def prepare_ready(repos, plans, before, folder):
    """The same folders as prepare(), from plans made elsewhere."""
    stacks = discover.all_stacks(repos)
    copy_plans(plans, folder / "plans", stacks)
    if before:
        copy_plans(before, folder / "before", stacks)
    if not has_state(folder / ("before" if before else "plans")):
        raise ReviewError("the plans show no existing resources; check the runner's Terraform state")

    # Plans can hold secrets, so keep them out of what the AI reads even if they sit inside --repos.
    secret = {path.resolve() for path in (plans, before) if path}
    private = shutil.ignore_patterns(*PRIVATE, "*.tfplan")

    def ignore(directory, names):
        hidden = {name for name in names if (Path(directory) / name).resolve() in secret}
        return hidden | private(directory, names)

    shutil.copytree(repos, folder / "github", ignore=ignore, symlinks=True)


def last_report(output):
    """The report is the last tool result that starts with 'Verdict:'."""
    report = ""
    for line in output.splitlines():
        message = json.loads(line).get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), list):
            continue
        for block in message["content"]:
            if block.get("type") != "tool_result":
                continue
            text = block.get("content")
            if isinstance(text, list) and text:
                text = text[0].get("text", "")
            text = str(text)
            if text.startswith("{"):
                text = json.loads(text).get("result", text)
            if isinstance(text, str) and text.startswith("Verdict:"):
                report = text
    return report


def ask_ai(folder, deploy, docs_sites, provider="claude-code", model=None):
    """Run one review on a prepared folder and return the report."""
    args = ["--plans", str(folder / "plans"),
            "--repos", str(folder / "github")]
    if (folder / "before").is_dir():
        args += ["--before", str(folder / "before")]
    for repository in deploy:
        args += ["--deploy", repository]
    for site in docs_sites:
        args += ["--docs-site", site]
    venv = ROOT / ".venv" / "bin" / "python"
    python = str(venv) if venv.exists() else sys.executable
    environment = {"PYTHONDONTWRITEBYTECODE": "1"}

    if provider != "claude-code":
        command = [python, str(ROOT / "reviewer" / "agent.py"), *args,
                   "--provider", provider, "--model", model or DEFAULT_MODEL[provider]]
        done = subprocess.run(command, env={**os.environ, **environment}, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=TIMEOUT)
        # The agent's one line per tool call goes to the run's log; the rest of its stderr only on failure.
        for line in done.stderr.splitlines():
            if line.startswith("tool "):
                print(line, file=sys.stderr)
        if done.returncode:
            raise ReviewError(f"the review failed: {done.stderr.strip()[-500:]}")
        return done.stdout.strip()

    server = {"command": python, "args": [str(ROOT / "reviewer" / "server.py"), *args], "env": environment}
    config = folder / "mcp.json"
    config.write_text(json.dumps({"mcpServers": {"planwitness": server}}))

    command = ["claude", "-p", "Review the planned change with planwitness",
               "--strict-mcp-config", "--mcp-config", str(config),
               "--allowedTools", "mcp__planwitness,Read,Grep,Glob",
               "--output-format", "stream-json", "--verbose"]
    done = subprocess.run(command, cwd=folder / "github", capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=TIMEOUT)
    report = last_report(done.stdout)
    if not report:
        raise ReviewError(f"the AI returned no report: {done.stderr.strip() or done.stdout[-500:]}")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repos", required=True, type=Path, help="folder with one folder per repository")
    parser.add_argument("--plans", type=Path, help="plan JSON made elsewhere: a folder of <stack>.json")
    parser.add_argument("--before", type=Path, help="with --plans: the same, planned from the base code")
    parser.add_argument("--infra", help="with --branch: name of the Terraform repository in --repos")
    parser.add_argument("--branch", help="branch with the change, planned here")
    parser.add_argument("--base", default="main", help="branch that is deployed now (default: main)")
    parser.add_argument("--deploy", action="append", default=[], help="a deployment repository; repeatable")
    parser.add_argument("--docs-site", action="append", default=["developer.hashicorp.com"],
                        help="a host whose pages count as docs; repeatable")
    # CI sets these two once, as variables, instead of editing the command.
    parser.add_argument("--provider", default=os.environ.get("PLANWITNESS_PROVIDER") or "claude-code",
                        choices=["claude-code", "anthropic", "openai"],
                        help="who judges: your Claude Code (default), or an API with its key in the environment; "
                             "or set PLANWITNESS_PROVIDER")
    parser.add_argument("--model", default=os.environ.get("PLANWITNESS_MODEL") or None,
                        help=f"model name, or set PLANWITNESS_MODEL; anthropic default: {DEFAULT_MODEL['anthropic']}")
    options = parser.parse_args()
    if options.provider not in ("claude-code", "anthropic", "openai"):
        parser.error(f"PLANWITNESS_PROVIDER: unknown provider {options.provider}")
    if options.provider == "openai" and not options.model:
        parser.error("--provider openai needs --model")
    if options.model and options.provider == "claude-code":
        parser.error("--model needs --provider anthropic or openai")
    if bool(options.plans) == bool(options.branch):
        parser.error("give either --plans or --branch")
    if options.branch and not options.infra:
        parser.error("--branch needs --infra")
    if options.before and not options.plans:
        parser.error("--before goes with --plans")
    if not options.repos.is_dir():
        parser.error(f"--repos: no such folder: {options.repos}")

    try:
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            if options.plans:
                prepare_ready(options.repos.resolve(), options.plans, options.before, folder)
            else:
                prepare(options.repos.resolve(), options.infra, options.branch, options.base, folder)
            print("analyzing the change", file=sys.stderr)
            report = ask_ai(folder, options.deploy, options.docs_site, options.provider, options.model)
    except (ReviewError, subprocess.TimeoutExpired) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
    except Exception:
        # A crash must not exit 1, which means "not safe".
        traceback.print_exc()
        sys.exit(2)
    print(report)
    sys.exit(0 if report.startswith("Verdict: SAFE") else 1)


if __name__ == "__main__":
    main()
