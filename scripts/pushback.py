"""Open a review thread on the changed line when the review finds a problem. The author resolves it to go ahead."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comment  # noqa: E402

MARKER = "<!-- planwitness-thread -->"
RESOLVE = "Resolve this conversation when you have dealt with it, or decided to go ahead anyway. It only asks you to look first."


def gh(*args, dry=False):
    done = subprocess.run(["gh", *args], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"gh {' '.join(args[:2])} failed: {done.stderr.strip()}")
    return done.stdout


def added_lines(patch):
    """(line number in the new file, text) of every added line in a diff."""
    found, number = [], 0
    for line in (patch or "").splitlines():
        if match := re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line):
            number = int(match[1])
        elif line.startswith("+"):
            found.append((number, line[1:]))
            number += 1
        elif not line.startswith(("-", "\\")):
            number += 1
    return found


def anchor(files, stack, hint):
    """Where to put the thread: the changed line that matches the cause, else the first changed line of the stack."""
    terraform = [f for f in files if f["filename"].endswith(".tf")]
    for group in ([f for f in terraform if f"/{stack}/" in f["filename"]], terraform):
        lines = [(f["filename"], n, text) for f in group for n, text in added_lines(f.get("patch"))]
        if lines:
            return next(((p, n) for p, n, text in lines if hint and hint in text), lines[0][:2])
    return (terraform or files or [{"filename": None}])[0]["filename"], None


def thread_text(report):
    lines = report.splitlines()
    verdict = lines[0].removeprefix("Verdict: ")
    bad = [f for f in comment.findings(lines) if f["answer"] != "safe"]
    if verdict == "SAFE":
        return verdict, f"{MARKER}\n**PlanWitness: this change is now safe.** Nothing is left to resolve."
    out = [MARKER, f"**PlanWitness: {verdict.lower()}.** Please look before you merge. The full answer is in the PlanWitness comment on this pull request.", ""]
    for f in bad:
        out += [f"**{f['change']}**: {f.get('why', 'no answer proven; see the report')}", ""]
        if f.get("what to change"):
            out += [f"**What to change:** {f['what to change']}", ""]
    return verdict, "\n".join(out + [RESOLVE])


def main(report_file, dry):
    path = Path(report_file)
    if not (path.exists() and path.stat().st_size):
        return
    report = path.read_text().strip()
    verdict, body = thread_text(report)
    repo, pr, sha = os.environ["GITHUB_REPOSITORY"], os.environ["PR"], os.environ["HEAD_SHA"]
    existing = gh("api", f"repos/{repo}/pulls/{pr}/comments", "--paginate", "--jq",
                  f'.[] | select(.body | startswith("{MARKER}")) | .id').split()
    if existing:
        print(f"{'would update' if dry else 'updating'} thread comment {existing[0]}")
        if not dry:
            gh("api", "-X", "PATCH", f"repos/{repo}/pulls/comments/{existing[0]}", "-f", f"body={body}")
        if verdict == "SAFE":
            resolve(repo, pr, int(existing[0]), dry)
        return
    if verdict == "SAFE":
        return
    lines = comment.findings(report.splitlines())
    first = next((f for f in lines if f["answer"] != "safe"), {})
    stack = first.get("change", "").split(" ")[0]
    hint = (re.search(r"forced by (\w+)", first.get("plan", "")) or [None, ""])[1]
    files = [json.loads(line) for line in gh(
        "api", f"repos/{repo}/pulls/{pr}/files", "--paginate", "--jq", ".[] | {filename, patch}").splitlines()]
    file, line = anchor(files, stack, hint)
    print(f"{'would open' if dry else 'opening'} a thread on {file}:{line}")
    if dry:
        print(body)
    elif file:
        where = ["-F", f"line={line}", "-f", "side=RIGHT"] if line else ["-f", "subject_type=file"]
        gh("api", f"repos/{repo}/pulls/{pr}/comments", "-f", f"body={body}", "-f", f"commit_id={sha}", "-f", f"path={file}", *where)


def resolve(repo, pr, comment_id, dry):
    owner, name = repo.split("/")
    query = ("query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100)"
             "{nodes{id isResolved comments(first:1){nodes{databaseId}}}}}}}")
    nodes = json.loads(gh("api", "graphql", "-f", f"query={query}", "-f", f"o={owner}", "-f", f"r={name}", "-F", f"n={pr}"))
    threads = nodes["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]
    for thread in threads:
        if thread["comments"]["nodes"][0]["databaseId"] == comment_id and not thread["isResolved"]:
            print(f"{'would resolve' if dry else 'resolving'} the thread")
            if not dry:
                gh("api", "graphql", "-f", "query=mutation($t:ID!){resolveReviewThread(input:{threadId:$t}){thread{id}}}", "-f", f"t={thread['id']}")


if __name__ == "__main__":
    main(sys.argv[1], "--dry-run" in sys.argv)
