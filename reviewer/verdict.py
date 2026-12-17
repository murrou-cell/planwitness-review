"""Check the AI's findings and work out the verdict. No AI and no provider knowledge here."""
import argparse
import json
import re
from pathlib import Path

import apps as code
import changes
import docs

VERDICTS = ("safe", "not safe", "cannot tell")
DATA_LOSS = ("yes", "no", "unknown")
# A name written like a setting: lower case words joined by underscores.
SETTING = re.compile(r"(?<![\w-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w-])")
ADVICE = "This is advice from an AI. The person applying still decides."
CHECKED = "Plan lines come from the plan. Quotes are checked to exist, not to support the answer."


def change_id(change):
    return f"{change['stack']} {change['resource']}"


def squash(text):
    return " ".join(str(text).split())


def check_quote(proof, text, where):
    quote = squash(proof.get("quote", ""))
    if len(quote) < 20 or quote not in squash(text):
        return f"{where} does not contain the quote \"{quote[:150]}\""
    # Keep the paragraphs holding the quote, to see which settings they talk about.
    proof["about"] = " ".join(block for block in docs.blocks(text) if quote in squash(block))
    return None


def check_docs_proof(proof, change):
    try:
        page = docs.get(change["provider"], proof["docs"])
    except OSError as error:
        return f"could not load the docs: {error}"
    if not page:
        return f"the registry has no docs for {proof['docs']}"
    proof["version"] = page["version"]
    return check_quote(proof, page["text"], f"the docs of {proof['docs']}")


def check_page_proof(proof, sites):
    try:
        text = docs.page(str(proof["url"]), tuple(sites))
    except OSError as error:
        return f"could not load the page: {error}"
    if text is None:
        return f"not an https page on a trusted site ({', '.join(sites) or 'none set'}): {proof['url']}"
    return check_quote(proof, text, proof["url"])


def check_proof(proof, repos, change, sites=()):
    """Return what is wrong with one proof, or None. It quotes your code or the official docs."""
    if isinstance(proof, dict):
        proof.pop("about", None)
    if isinstance(proof, dict) and "docs" in proof:
        return check_docs_proof(proof, change)
    if isinstance(proof, dict) and "url" in proof:
        return check_page_proof(proof, sites)
    if not isinstance(proof, dict) or not {"file", "line", "quote"} <= proof.keys():
        return "a proof needs docs or url with quote, or file, line and quote"
    repos = Path(repos).resolve()
    path = (repos / str(proof["file"])).resolve()
    if not path.is_relative_to(repos) or not path.is_file():
        return f"no such file: {proof['file']}"
    lines = path.read_text(errors="replace").splitlines()
    number, quote = proof["line"], str(proof["quote"]).strip()
    if not isinstance(number, int) or not 1 <= number <= len(lines):
        return f"{proof['file']} has no line {number}"
    if len(quote) < 5 or quote not in lines[number - 1]:
        return f"{proof['file']}:{number} does not contain the quote \"{quote[:150]}\""
    return None


def names_setting(text, settings):
    """True if the text mentions one of the settings, written as instance_type or instance type."""
    return any(re.search(rf"\b{name.replace('_', '[_ ]')}s?\b", text, re.IGNORECASE) for name in settings)


def check_downtime(verdict, apps, downtime, source):
    """downtime: {app: estimate}. A 'not safe' answer has to estimate; it may be wrong, but not empty."""
    if not isinstance(downtime, dict) or set(downtime) != set(apps):
        return ["downtime needs one entry for each app in apps, and no others"]
    estimates = [str(value).strip().lower() for value in downtime.values()]
    if verdict == "not safe" and any(e in ("", "unknown") for e in estimates):
        return ["give a plausible downtime estimate for each app, not 'unknown'"]
    if any(e not in ("", "none", "unknown") for e in estimates) and not source:
        return ["a downtime estimate needs downtime_source: what it rests on"]
    return []


def plan_fact(change):
    """What the plan itself says happens to the resource; written by code, never by the AI."""
    actions = change.get("actions") or []
    forced = ", ".join(change.get("replaced_because") or [])
    forced = f" (forced by {forced})" if forced else ""
    if actions == ["delete", "create"]:
        return f"destroyed, then created again{forced}"
    if actions == ["create", "delete"]:
        return f"a new one is created, then the old one is destroyed{forced}"
    if actions == ["delete"]:
        return "destroyed"
    if actions == ["update"]:
        return f"changed in place: {', '.join(change.get('values') or {}) or 'values known after apply'}"
    if actions == ["no-op"]:
        return f"only moved from {change.get('moved_from')}"
    return " then ".join(actions) or "no actions listed"


def unknown_settings(fix, proofs, repos, change, sites):
    """Setting names in a suggested change that nothing the AI could have read contains, so likely made up."""
    named = set(SETTING.findall(fix))
    if not named:
        return []
    own = change["provider"].rsplit("/", 1)[-1] + "_"
    kinds = {change["type"], *(str(p["docs"]) for p in proofs if "docs" in p),
             *(name for name in named if name.startswith(own))}
    try:
        pages = {kind: docs.get(change["provider"], kind) for kind in kinds}
        texts = [docs.page(str(p["url"]), tuple(sites)) or "" for p in proofs if "url" in p]
    except OSError as error:
        return [f"could not load the docs: {error}"]
    if not pages.get(change["type"]):
        return []  # Without the resource's own docs there is nothing to hold the names against.
    texts += [f"{kind} {page['text']}" for kind, page in pages.items() if page]
    texts += [line for _, _, line in code.lines(repos)] + [json.dumps(change)]
    return sorted(named - {name for text in texts for name in SETTING.findall(text)})


def check_fix(finding, repos, change, sites):
    """A suggested change has to rest on documentation, so the AI reads before it advises."""
    if not str(finding.get("fix") or "").strip():
        return []
    support = finding.get("fix_proof")
    if not isinstance(support, list) or not support:
        return ["fix needs fix_proof: quote the docs or a trusted page for what it relies on, or leave fix empty"]
    if not all(isinstance(p, dict) and ("docs" in p or "url" in p) for p in support):
        return ["fix_proof takes docs and page quotes only"]
    errors = [error for error in (check_proof(p, repos, change, sites) for p in support) if error]
    if errors:
        return errors
    cited = support + [p for p in finding.get("proof") or [] if isinstance(p, dict)]
    if unknown := unknown_settings(str(finding["fix"]), cited, repos, change, sites):
        errors.append(f"fix names {', '.join(unknown)}, which neither the docs nor the code have: "
                      "check the name with get_docs, add a fix_proof quote from a page that has it, or leave fix empty")
    return errors


def check_finding(finding, result, repos, sites=()):
    """Return the problems with a finding; an empty list means it is accepted."""
    if not isinstance(finding, dict):
        return ["a finding must be an object"]
    change = next((c for c in result["changes"] if change_id(c) == finding.get("change")), None)
    if not change:
        return [f"unknown change: {finding.get('change')}"]
    errors = []
    verdict, apps, downtime = finding.get("verdict"), finding.get("apps") or [], finding.get("downtime") or {}
    if verdict not in VERDICTS:
        errors.append(f"verdict must be one of: {', '.join(VERDICTS)}")
    data_loss = finding.get("data_loss")
    if data_loss not in DATA_LOSS:
        errors.append(f"data_loss must be one of: {', '.join(DATA_LOSS)}")
    if not str(finding.get("reason") or "").strip():
        errors.append("reason is missing")
    errors += check_fix(finding, repos, change, sites)
    if verdict == "safe" and (apps or downtime or data_loss != "no"):
        errors.append("a safe change has no apps, no downtime and data_loss 'no'")
    if verdict == "cannot tell" and data_loss == "yes":
        errors.append("a change that loses data is 'not safe'")
    known = result.get("apps") or {}
    if known and (unknown := [a for a in apps or [] if a not in known]):
        errors.append(f"unknown app: {', '.join(map(str, unknown))}; the apps are: {', '.join(known)}")
    errors += check_downtime(verdict, apps, downtime, finding.get("downtime_source"))
    proofs = finding.get("proof") or []
    if not isinstance(proofs, list):
        return errors + ["proof must be a list"]
    errors += [error for error in (check_proof(p, repos, change, sites) for p in proofs) if error]
    documented = [p for p in proofs if isinstance(p, dict) and (p.get("docs") == change["type"] or "url" in p)]
    if verdict in ("safe", "not safe"):
        settings = list(change.get("values") or {})
        # A destroy is proven by the plan itself, so 'not safe' needs no quote for it.
        if not documented and not (verdict == "not safe" and "delete" in (change.get("actions") or [])):
            errors.append(f"quote the docs of {change['type']} or a trusted page")
        elif change.get("actions") == ["update"] and settings and not any(
                names_setting(p.get("about", ""), settings) for p in documented):
            errors.append(f"no docs quote is about what changes: {', '.join(settings)}")
    if verdict == "safe" and not any(isinstance(p, dict) and "file" in p for p in proofs):
        errors.append("a safe change also needs a line from the code")
    return errors


def decide(result, findings, repos, sites=()):
    """The overall verdict: the worst finding wins, and anything unanswered is 'cannot tell'."""
    accepted, rejected = [], []
    for finding in findings:
        errors = check_finding(finding, result, repos, sites)
        if errors:
            rejected.append({"finding": finding, "errors": errors})
        else:
            change = next(c for c in result["changes"] if change_id(c) == finding["change"])
            accepted.append({**finding, "plan": plan_fact(change)})
    answered = {f["change"] for f in accepted}
    # A rejected attempt is noise once a later attempt for the same change was accepted.
    rejected = [r for r in rejected if not (isinstance(r["finding"], dict) and r["finding"].get("change") in answered)]
    reasons = [f"no proven answer for {change_id(c)}" for c in result["changes"] if change_id(c) not in answered]
    reasons += [f"cannot tell for {f['change']}" for f in accepted if f["verdict"] == "cannot tell"]
    reasons += [f"users of {change_id(c)} are unknown" for c in result["changes"] if not c["used_by_complete"]]
    reasons += [f"not traced: {item}" for item in result["not_traced"]]
    if any(f["verdict"] == "not safe" for f in accepted):
        verdict = "not safe"
    else:
        verdict = "cannot tell" if reasons else "safe"
    losses = {f["data_loss"] for f in accepted}
    # Any open question means "no data loss" cannot be claimed.
    data_loss = "yes" if "yes" in losses else "unknown" if "unknown" in losses or reasons else "no"
    return {"verdict": verdict, "data_loss": data_loss, "findings": accepted, "rejected": rejected,
            "reasons": reasons, "deployment": result.get("deployment", {})}


def proof_text(proof):
    if "docs" in proof:
        return f"docs of {proof['docs']} {proof.get('version', '')}: \"{squash(proof['quote'])}\""
    if "url" in proof:
        return f"{proof['url']}: \"{squash(proof['quote'])}\""
    return f"{proof['file']}:{proof['line']}"


def report(outcome):
    lines = [f"Verdict: {outcome['verdict'].upper()}", f"Data loss: {outcome['data_loss']}", ADVICE, CHECKED]
    for f in outcome["findings"]:
        lines += ["", f"{f['change']}: {f['verdict']}",
                  f"  plan: {f['plan']}",
                  f"  why: {squash(f['reason'])}",
                  f"  data loss: {f['data_loss']}",
                  f"  apps: {', '.join(f.get('apps', [])) or '-'}"]
        lines += [f"  downtime of {app} (estimate): {value}" for app, value in (f.get("downtime") or {}).items()]
        if f.get("downtime_source"):
            lines.append(f"  estimate based on: {squash(f['downtime_source'])}")
        if str(f.get("fix") or "").strip():
            lines.append(f"  what to change: {squash(f['fix'])}")
            lines += [f"  quote for the change: {proof_text(p)}" for p in f["fix_proof"]]
        elif f["verdict"] == "not safe":
            lines.append("  what to change: no documented change found")
        lines += [f"  quote: {proof_text(p)}" for p in f.get("proof", [])]
    if outcome["deployment"]:
        lines += ["", "Deployment files (what should happen, not what runs now):"]
        lines += [f"  {app}: {', '.join(files)}" for app, files in outcome["deployment"].items()]
    if outcome["reasons"]:
        lines += ["", "Open questions:"] + [f"  {r}" for r in outcome["reasons"]]
    for r in outcome["rejected"]:
        name = r["finding"].get("change") if isinstance(r["finding"], dict) else r["finding"]
        lines += ["", f"Rejected finding for {name}: {'; '.join(r['errors'])}"]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plans", help="plan JSON file or folder")
    parser.add_argument("findings", help="JSON file with a list of findings")
    parser.add_argument("--before", help="plans of the code without the change")
    parser.add_argument("--repos", help="folder with one subfolder per repository; proof paths start there")
    parser.add_argument("--deploy", action="append", default=[], help="repository in --repos that deploys apps")
    parser.add_argument("--docs-site", action="append", default=[], help="host whose pages count as docs")
    args = parser.parse_args()
    before = changes.load(args.before) if args.before else None
    result = changes.get_changes(changes.load(args.plans), before, args.repos, args.deploy)
    outcome = decide(result, json.loads(Path(args.findings).read_text()), args.repos or ".", args.docs_site)
    print(report(outcome))
    raise SystemExit(0 if outcome["verdict"] == "safe" else 1)
