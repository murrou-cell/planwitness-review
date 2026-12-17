"""Turn the PlanWitness report into a pull request comment: why it failed, what to change, then the full report."""
import re
import sys
from pathlib import Path

MARKER = "<!-- planwitness -->"
HEADING = re.compile(r"^(\S.*): (safe|not safe|cannot tell)$")
ICON = {"SAFE": "✅", "NOT SAFE": "❌", "CANNOT TELL": "❓"}


def findings(lines):
    """One dict per finding block: its heading and its indented 'name: value' lines."""
    found = []
    for line in lines:
        if match := HEADING.match(line):
            found.append({"change": match[1], "answer": match[2], "downtime": [], "quotes": []})
        elif found and line.startswith("  ") and ": " in line:
            name, value = line.strip().split(": ", 1)
            if name.startswith("downtime of"):
                found[-1]["downtime"].append(f"{name[12:].split(' (')[0]}: {value}")
            elif name == "quote":
                found[-1]["quotes"].append(value)
            else:
                found[-1][name] = value
    return found


def reviewed(found):
    """The discovery output as a list: which repositories were read and why."""
    path = Path(found)
    lines = path.read_text().strip().splitlines() if path.exists() else []
    if not lines:
        return []
    items = [f"- `{name}`: {why}" for name, why in (line[10:].split(": ", 1) for line in lines[1:])]
    return ["### Repositories reviewed", "", lines[0].capitalize() + ".", ""] + items + [""]


def comment(report, ai_note, run_url, found=""):
    lines = report.splitlines()
    verdict = lines[0].removeprefix("Verdict: ")
    out = [MARKER, f"## {ICON.get(verdict, '')} PlanWitness: {verdict.lower()}", ""]
    if ai_note:
        out += [f"> ⚠️ {ai_note}", ""]
    for f in findings(lines):
        if f["answer"] == "safe":
            continue
        out += [f"### `{f['change']}`: {f['answer']}", "", f"**What the plan does:** {f.get('plan', '-')}", "",
                f"**Why it is a problem:** {f.get('why', '-')}", ""]
        if f.get("data loss") == "yes":
            out += ["**Data loss:** yes", ""]
        if f.get("apps") not in (None, "-"):
            out += [f"**Apps affected:** {f['apps']}"] + [f"- {item} (estimate)" for item in f["downtime"]] + [""]
        if f.get("what to change"):
            out += [f"**What to change:** {f['what to change']}", ""]
    out += reviewed(found)
    out += ["<details><summary>Full report</summary>", "", "```", report, "```", "", "</details>", "",
            f"[Workflow run]({run_url}). This is advice from an AI; the person applying still decides."]
    return "\n".join(out)


def not_run(ai_note, run_url):
    return "\n".join([MARKER, "## ⚠️ PlanWitness: no review", "",
                      "The review did not run, so this change has **no safety answer**. A missing plan is never a pass. "
                      "The usual cause is that your Terraform planner has not planned every stack yet, or a plan failed.", "",
                      f"[Workflow run]({run_url})"])


if __name__ == "__main__":
    report_file, ai_note, run_url, found = sys.argv[1:5]
    path = Path(report_file)
    print(comment(path.read_text().strip(), ai_note, run_url, found) if path.exists() and path.stat().st_size
          else not_run(ai_note, run_url))
