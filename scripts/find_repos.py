#!/usr/bin/env python3
"""Find the repositories that use this infrastructure: clone those the config allows and keep the ones that match the plans.

  scripts/find_repos.py --owner my-org --plans plans/ --out repos/ [--config reviewer.yml] [--skip infra]
Runs as its own step, so the AI that reviews the code never sees the token. GITHUB_TOKEN is optional for public repositories.
Exit code: 0 searched, 2 could not search. A repository that cannot be cloned is never silently skipped.
"""
import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "reviewer"))
import changes  # noqa: E402
import propose  # noqa: E402
import related  # noqa: E402

MAX_REPOS = 100  # over this the include list has to be narrowed; nothing is left out quietly


class FindError(Exception):
    pass


def api(path):
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"https://api.github.com/{path}", headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def own_account(owner, fetch):
    try:
        return fetch("user")["login"].lower() == owner.lower()
    except urllib.error.HTTPError:  # no token, or one that is not a person's
        return False


def pages(path, fetch):
    page, found = 1, []
    while batch := fetch(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}"):
        found += batch
        page += 1
    return found


def list_repos(owner, fetch=api):
    """Names of the owner's repositories the token can see, without forks and archived ones."""
    try:
        found = pages(f"orgs/{owner}/repos", fetch)
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        # users/<name>/repos lists only public ones, even to their owner.
        found = pages("user/repos?affiliation=owner" if own_account(owner, fetch) else f"users/{owner}/repos", fetch)
    return [r["name"] for r in found if not r["fork"] and not r["archived"]]


def clone(owner, name, target):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if token := env.get("GITHUB_TOKEN"):
        # Passed through the environment, so the token is not in the process list or the clone's config.
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraHeader", GIT_CONFIG_VALUE_0=f"Authorization: Basic {basic}")
    url = f"https://github.com/{owner}/{name}.git"
    done = subprocess.run(["git", "clone", "-q", "--depth", "1", url, str(target)], env=env, capture_output=True, text=True)
    if done.returncode:
        raise FindError(f"cannot clone {owner}/{name}: {done.stderr.strip()}")
    shutil.rmtree(target / ".git")


def find(plans, names, out, config, fetch_repo):
    """Fill out with the matching repositories and the deployment ones; return {app: why it was picked}."""
    wanted = [n for n in names if n in config["deploy"] or related.allowed(n, config)]
    if len(wanted) > MAX_REPOS:
        raise FindError(f"{len(wanted)} repositories to search, over the limit of {MAX_REPOS}: narrow include or exclude")
    if absent := sorted(set(config["deploy"] + config["always"]) - set(wanted)):
        raise FindError(f"the config names {', '.join(absent)}, not found among the repositories")
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise FindError(f"{out} is not empty")
    for name in wanted:
        fetch_repo(name, out / name)
    # A repository kept here gets read by the AI, so strings shared by chance do not count.
    picked, _ = related.select(plans, out, config, keep=propose.worth_searching)
    for name in wanted:
        if name not in picked and name not in config["deploy"]:
            shutil.rmtree(out / name)
    return picked, len(wanted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", required=True, help="GitHub organisation or user")
    parser.add_argument("--plans", required=True, help="folder with one <stack>.json per stack")
    parser.add_argument("--out", required=True, help="empty folder for the matching repositories")
    parser.add_argument("--config", help="reviewer.yml")
    parser.add_argument("--skip", action="append", default=[], help="repository to leave out, such as the Terraform one")
    args = parser.parse_args()
    try:
        names = [n for n in list_repos(args.owner) if n not in args.skip]
        picked, searched = find(changes.load(args.plans), names, Path(args.out), related.load_config(args.config),
                                lambda name, target: clone(args.owner, name, target))
    except (FindError, ValueError, OSError) as error:
        print(f"could not search: {error}", file=sys.stderr)
        sys.exit(2)
    print(f"searched {searched} repositories of {args.owner}, {len(picked)} use this infrastructure")
    for name, why in sorted(picked.items()):
        print(f"related   {name}: {why}")


if __name__ == "__main__":
    main()
