"""Find where application code mentions something a Terraform resource holds. Exact text only."""
import itertools
import re
from pathlib import Path

import discover

SKIP = {"node_modules", "vendor", "venv", "__pycache__", "dist", "build"}
# The only hidden paths that are read; they hold pipelines, not secrets.
CI = {".github", ".gitlab-ci.yml", ".circleci"}
VARIABLE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")


def load(repos, deploy=()):
    """Every folder under repos is a repository; without Terraform stacks and not marked as deployment, an app."""
    if not repos:
        return {}
    return {folder.name: str(folder) for folder in sorted(Path(repos).resolve().iterdir())
            if folder.is_dir() and not folder.name.startswith(".") and folder.name not in deploy
            and not discover.stacks(folder)}


def strings(value):
    """Every key and text value inside a resource's attributes."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)
    elif isinstance(value, str):
        yield value


def terms(values):
    """What app code could mention: variable names, and names or addresses (not plain words)."""
    found = set()
    for text in strings(values):
        found.update(VARIABLE.findall(text))
        if len(text) >= 6 and not text.isalpha() and not any(c.isspace() for c in text):
            found.add(text)
    return found


def files(folder):
    """(name, path) of every file that may be read; hidden files such as .env are not, CI files are."""
    folder = Path(folder)
    for path in sorted(folder.rglob("*")):
        parts = path.relative_to(folder).parts
        if any((p.startswith(".") and p not in CI) or p in SKIP for p in parts) or path.is_symlink() or not path.is_file():
            continue
        yield "/".join(parts), path


def text_of(path):
    """The text of a file, or None if it is large or binary."""
    data = path.read_bytes() if path.stat().st_size <= 500_000 else b"\0"
    return None if b"\0" in data else data.decode(errors="replace")


def lines(folder):
    """(file, line number, text) of every readable file."""
    for name, path in files(folder):
        for number, text in enumerate((text_of(path) or "").splitlines(), 1):
            yield name, number, text


def whole(words):
    """Match any of the words, but not as part of a longer name."""
    either = "|".join(map(re.escape, sorted(words, key=len, reverse=True)))
    return re.compile(rf"(?<![\w-])(?:{either})(?![\w-])")


def sources(apps, repos=None, deploy=()):
    """(repository, file, its lines, the apps it belongs to). A deployment file belongs to the apps it names."""
    for app, folder in apps.items():
        for file, found in itertools.groupby(lines(folder), key=lambda line: line[0]):
            yield app, file, list(found), [app]
    names = whole(apps) if apps else None
    for repo in deploy:
        for file, found in itertools.groupby(lines(Path(repos) / repo), key=lambda line: line[0]):
            found = list(found)
            named = sorted({name for _, _, text in found for name in names.findall(text)}) if names else []
            yield repo, file, found, named


def deployment(apps, repos=None, deploy=()):
    """{app: files that say how it is built, deployed or started}."""
    found = {}
    for repo, file, _, owners in sources(apps, repos, deploy):
        if repo in deploy or file.split("/")[0] in CI | {"deploy", "Dockerfile"}:
            for app in owners:
                found.setdefault(app, []).append(f"{repo}/{file}")
    return found


def find(apps, resources, repos=None, deploy=()):
    """resources: {resource: terms}. Returns one entry per app, file, term and resource."""
    holders = {}
    for resource, held in resources.items():
        for term in held:
            holders.setdefault(term, []).append(resource)
    # A value most resources share, such as a region, identifies none of them.
    shared = max(3, len(resources) // 2)
    holders = {term: held for term, held in holders.items() if len(held) <= shared}
    if not holders:
        return []
    pattern = whole(holders)
    matches = {}
    for repo, file, found, owners in sources(apps, repos, deploy):
        for _, number, text in found:
            for term in pattern.findall(text):
                for resource in holders[term]:
                    for app in owners or [None]:
                        matches.setdefault((app, repo, file, term, resource), number)
    return [{"app": app, "repo": repo, "file": file, "line": number, "match": term, "on": resource}
            for (app, repo, file, term, resource), number in sorted(matches.items(), key=str)]
