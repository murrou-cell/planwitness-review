"""Pick the repositories that are related to this infrastructure, inside the limits set in a config file."""
import argparse
from fnmatch import fnmatch
from pathlib import Path

import yaml

import apps as app_code
import changes

DEFAULTS = {
    "include": ["*"],  # only these repositories are ever opened
    "exclude": [],
    "always": [],      # apps to review even when nothing in them matches
    "deploy": [],      # repositories that only deploy apps
}


def load_config(path=None):
    given = (yaml.safe_load(Path(path).read_text()) or {}) if path else {}
    if unknown := sorted(set(given) - set(DEFAULTS)):
        raise ValueError(f"unknown setting in {path}: {', '.join(unknown)}")
    return {**DEFAULTS, **given}


def allowed(name, config):
    included = any(fnmatch(name, pattern) for pattern in config["include"])
    return included and not any(fnmatch(name, pattern) for pattern in config["exclude"])


def select(plans, repos, config, keep=lambda term: True):
    """Return {app: why it was picked} and the apps that were opened but showed no link."""
    candidates = {name: folder for name, folder in app_code.load(repos, config["deploy"]).items()
                  if allowed(name, config)}
    deploy = [name for name in config["deploy"] if (Path(repos) / name).is_dir()]

    picked = {}
    terms = {resource: {t for t in held if keep(t)} for resource, held in changes.resource_terms(plans).items()}
    for match in app_code.find(candidates, terms, repos, deploy):
        if match["app"]:
            picked.setdefault(match["app"], f"{match['repo']}/{match['file']}:{match['line']} has {match['match']}")
    for name in config["always"]:
        if name not in candidates:
            raise ValueError(f"'always' names {name}, which is not an app inside include/exclude")
        picked.setdefault(name, "listed under always")

    return picked, sorted(set(candidates) - set(picked))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plans", help="folder with one <stack>.json per stack")
    parser.add_argument("--repos", required=True, help="folder with one subfolder per repository")
    parser.add_argument("--config", help="reviewer.yml")
    args = parser.parse_args()

    picked, left_out = select(changes.load(args.plans), args.repos, load_config(args.config))
    for name, why in sorted(picked.items()):
        print(f"related   {name}: {why}")
    for name in left_out:
        print(f"no link   {name}")
