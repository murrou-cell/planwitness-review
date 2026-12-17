"""List what a Terraform plan changes and what each change is connected to. No provider knowledge."""
import argparse
import json
from pathlib import Path

import apps as app_code
import discover
from graph import Graph, plain

EMPTY = (None, "", [], {}, 0, False)


def load(path):
    """One plan file, or a folder with one <stack>.json per stack."""
    path = Path(path)
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    return {f.stem: json.loads(f.read_text()) for f in files}


def state_resources(module):
    yield from module.get("resources", [])
    for child in module.get("child_modules", []):
        yield from state_resources(child)


def connections(plans):
    """Pairs of (user, used), each side being (stack, resource)."""
    graph = Graph(plans)
    pairs = {(user, (stack, used)) for user, targets in graph.edges.items() for stack, used, _ in targets}
    # Destroyed resources are gone from the code, so their links only exist in the state.
    for stack, plan in plans.items():
        root = plan.get("prior_state", {}).get("values", {}).get("root_module", {})
        for res in state_resources(root):
            for used in res.get("depends_on", []):
                if res["mode"] == "managed" and "data." not in used:
                    pairs.add(((stack, plain(res["address"])), (stack, plain(used))))
    return pairs, sorted(graph.unlinked)


def everything_using(node, pairs):
    """Direct and indirect users of a resource."""
    found, queue = set(), [node]
    while queue:
        current = queue.pop()
        for user, used in pairs:
            if used == current and user not in found:
                found.add(user)
                queue.append(user)
    return found - {node}


def is_sensitive(mark):
    if isinstance(mark, dict):
        return any(map(is_sensitive, mark.values()))
    if isinstance(mark, list):
        return any(map(is_sensitive, mark))
    return mark is True


def hidden(change, name):
    """Sensitive before or after the change."""
    return any(is_sensitive((change.get(side) or {}).get(name)) for side in ("before_sensitive", "after_sensitive"))


def current_values(change):
    """How the resource is set today; 0 and False are kept because 'backups: 0' matters."""
    return {name: "(sensitive)" if hidden(change, name) else value
            for name, value in sorted((change.get("before") or {}).items()) if value not in (None, "", [], {})}


def changed_values(change):
    """Attribute -> [old, new] with sensitive values hidden, plus the names only known after apply."""
    before, after = change.get("before") or {}, change.get("after") or {}
    unknown = change.get("after_unknown") or {}
    result, recomputed = {}, []
    for name in sorted(set(before) | set(after) | set(unknown)):
        old, new = before.get(name), after.get(name)
        if is_sensitive(unknown.get(name)):
            if old not in EMPTY:
                recomputed.append(name)
            continue
        if old == new or (old in EMPTY and new in EMPTY):
            continue
        if hidden(change, name):
            old = new = "(sensitive)"
        result[name] = [old, new]
    return result, recomputed


def old_connections(before, plans):
    """Connections in the code before the change, with moved resources under their new address."""
    moved = {(stack, plain(rc["previous_address"])): (stack, plain(rc["address"]))
             for stack, plan in plans.items()
             for rc in plan.get("resource_changes", []) if rc.get("previous_address")}
    pairs, not_traced = connections(before)
    return {(moved.get(user, user), moved.get(used, used)) for user, used in pairs}, not_traced


def resource_terms(plans):
    """What each resource holds, now or after the change, without sensitive values."""
    found = {}
    for stack, plan in plans.items():
        for rc in plan.get("resource_changes", []):
            if rc["mode"] != "managed":
                continue
            held = found.setdefault(f"{stack} {plain(rc['address'])}", set())
            for side in ("before", "after"):
                values = rc["change"].get(side) or {}
                held |= app_code.terms({k: v for k, v in values.items() if not hidden(rc["change"], k)})
    return found


def missing_plans(plans, before, stacks):
    """A stack without a plan is invisible, so it has to be reported."""
    missing = [f"stack {name}: no plan received" for name in sorted((set(stacks) | set(before or {})) - set(plans))]
    if before:
        # A new stack has nothing in its state yet, so it needs no plan from before.
        missing += [f"stack {name}: no plan from before the change" for name, plan in sorted(plans.items())
                    if name not in before and plan.get("prior_state", {}).get("values")]
    return missing


def get_changes(plans, before=None, repos=None, deploy=()):
    """before: plans of the code without the change. repos: folder with one subfolder per repository.
    deploy: names of the repositories in it that only deploy applications."""
    apps = app_code.load(repos, deploy)
    absent = [name for name in deploy if not (repos and (Path(repos) / name).is_dir())]
    deploy = [name for name in deploy if name not in absent]
    found = app_code.find(apps, resource_terms(plans), repos, deploy)
    matches = [m for m in found if m["app"]]
    pairs, not_traced = connections(plans)
    if before:
        old_pairs, old_not_traced = old_connections(before, plans)
        pairs |= old_pairs
        not_traced = sorted(set(not_traced) | set(old_not_traced))
    not_traced += [f"app {name}: nothing in it matches the Terraform"
                   for name in sorted(set(apps) - {m["app"] for m in matches})]
    not_traced += [f"deployment repository {name}: not found" for name in absent]
    not_traced += sorted({f"{m['repo']}/{m['file']}: mentions {m['match']} but names no app"
                          for m in found if not m["app"]})
    not_traced += missing_plans(plans, before, discover.all_stacks(repos) if repos else [])
    changes = []
    for stack, plan in plans.items():
        for rc in plan.get("resource_changes", []):
            actions, moved_from = rc["change"]["actions"], rc.get("previous_address")
            if rc["mode"] != "managed" or (actions == ["no-op"] and not moved_from):
                continue
            node = (stack, plain(rc["address"]))
            existed = "update" in actions or "delete" in actions
            values, recomputed = changed_values(rc["change"]) if existed else ({}, [])
            affected = {" ".join(n) for n in everything_using(node, pairs) | {node}}
            changes.append({
                "stack": stack,
                "resource": rc["address"],
                "type": rc.get("type"),
                "provider": rc.get("provider_name"),
                "actions": actions,
                "moved_from": moved_from,
                "replaced_because": [".".join(map(str, path)) for path in rc["change"].get("replace_paths", [])],
                "values": values,
                "recomputed": recomputed,
                "current": current_values(rc["change"]) if existed else {},
                "uses": sorted(" ".join(used) for user, used in pairs if user == node),
                "used_by": sorted(" ".join(user) for user in everything_using(node, pairs)),
                # A destroyed resource is no longer in the new code, so its users may be missing.
                "used_by_complete": bool(before) or actions != ["delete"],
                "app_matches": [m for m in matches if m["on"] in affected],
            })
    return {"changes": changes, "apps": apps, "deployment": app_code.deployment(apps, repos, deploy),
            "not_traced": not_traced}


def as_text(result):
    lines = [f"applications: {', '.join(result['apps'])}"] if result["apps"] else []
    for c in result["changes"]:
        lines.append(f"{c['stack']} {c['resource']}: {' then '.join(c['actions'])}")
        if c["moved_from"]:
            lines.append(f"  moved from: {c['moved_from']}")
        # A destroy changes every attribute, so only updates and replacements list values.
        if "create" in c["actions"] or "update" in c["actions"]:
            lines += [f"  {name}: {old!r} -> {new!r}" for name, (old, new) in c["values"].items()]
        if c["recomputed"]:
            lines.append(f"  recalculated after apply: {len(c['recomputed'])} attributes")
        lines.append(f"  uses: {', '.join(c['uses']) or '-'}")
        used_by = c["used_by"] if c["used_by_complete"] else c["used_by"] + ["UNKNOWN (no plans from before the change)"]
        lines.append(f"  used by: {', '.join(used_by) or '-'}")
        lines += [f"  app {m['app']}: {m['repo']}/{m['file']}:{m['line']} has {m['match']} (on {m['on']})"
                  for m in c["app_matches"]]
    lines += [f"deployment of {app}: {', '.join(files)}" for app, files in result.get("deployment", {}).items()]
    lines += [f"NOT TRACED: {item}" for item in result["not_traced"]]
    return "\n".join(lines + ([] if result["changes"] else ["No changes."]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plans", help="plan JSON file, or a folder with one <stack>.json per stack")
    parser.add_argument("--before", help="the same, planned from the code without the change")
    parser.add_argument("--repos", help="folder with one subfolder per repository")
    parser.add_argument("--deploy", action="append", default=[], help="repository in --repos that deploys apps")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = get_changes(load(args.plans), load(args.before) if args.before else None, args.repos,
                         args.deploy)
    print(json.dumps(result, indent=2) if args.json else as_text(result))
