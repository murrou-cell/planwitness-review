"""MCP server: lets any AI agent review one planned change. The checks stay in verdict.py."""
import argparse

from mcp.server import MCPServer

import changes
import docs
import verdict

INSTRUCTIONS = """Review a planned Terraform change: is it safe to apply, is data lost, which applications are affected
(they go down, lose data, or cannot do their job because something they rely on is down), and for how long.
1. get_changes. 2. For each change, get_docs (search_docs and get_page for
what the provider docs do not say), and read the code that uses the resource, including the app files
in app_matches. A match is only shared text: read the code to see what it means.
Read the files listed under deployment too: they say how an app is built, started and copied, and what a
deploy needs. They show what should happen, not what runs now, and finding none does not prove that nothing
starts the app.
A stop, restart or removal is still safe if the code and deployment files show that nothing depends on the
resource, or that another copy keeps serving; give those lines as the code proof. Otherwise it is not safe.
To find the affected apps, read who calls, reads from or feeds the resource, not only who runs on it.
Data loss means something that exists today cannot be recovered after this change, including backups and restore
points. What can be rebuilt from the repositories or set again (a password can be reset) is not lost, and neither
are local logs or copies of code or settings. Say only what happens and what is lost; never list what is
not affected. If code or a
resource stores something that cannot be rebuilt and you cannot tell whether it survives, say 'unknown'.
Estimate downtime for each affected app even though you cannot be certain: use documented figures if any,
otherwise your experience of how long such steps usually take, including the time for a person to notice and
redeploy where nothing does it automatically. Give a range and say what you assumed.
Before you suggest a change in fix, read the documentation for every step it relies on and quote it in fix_proof.
If you find no support for a change, leave fix empty.
State how a resource, a service or a tool behaves only if you read it in the docs or the code. If you have not,
search for it; if you still cannot find it, say you could not confirm it. This holds for every sentence you write:
reason, fix and downtime_source. How long a step takes may stay an estimate, but what happens may not.
3. submit_finding for every change. 4. get_verdict, and show it unchanged.
Only quote text you have read. If you cannot tell, say 'cannot tell'."""

server = MCPServer("planwitness", instructions=INSTRUCTIONS)
findings = []
args = None


def load():
    before = changes.load(args.before) if args.before else None
    return changes.get_changes(changes.load(args.plans), before, args.repos, args.deploy)


@server.tool()
def get_changes() -> dict:
    """What the plan changes or destroys, what is connected to it, which apps mention it, how apps are deployed,
    and where the code is."""
    return {**load(), "code_folder": args.repos}


@server.tool()
def get_docs(change: str, resource_type: str = "") -> str:
    """Official docs for the resource of a change ('<stack> <resource>'), or for another type of its provider."""
    found = next((c for c in load()["changes"] if verdict.change_id(c) == change), None)
    if not found:
        return f"unknown change: {change}"
    kind = resource_type or found["type"]
    page = docs.get(found["provider"], kind)
    return page["text"] if page else f"the registry has no docs for {kind}"


@server.tool()
def get_page(url: str) -> str:
    """Text of an official vendor page, for behaviour the provider docs do not describe."""
    sites = ", ".join(args.docs_site) or "none set"
    try:
        text = docs.page(url, tuple(args.docs_site))
    except OSError as error:
        return f"could not load the page: {error}"
    return text if text is not None else f"only https pages without a query on these sites: {sites}"


@server.tool()
async def search_docs(query: str) -> list[dict] | str:
    """Search AWS documentation, then read a page with get_page before you quote it. Search in general words
    (service, setting, error): never put names, addresses or code from the repositories in the query."""
    if docs.AWS_DOCS not in args.docs_site:
        return f"no documentation search: {docs.AWS_DOCS} is not a trusted site here"
    try:
        found = await docs.search_aws(query, tuple(args.docs_site))
    except Exception as error:
        return f"the search failed: {error}"
    return found or "no page on a trusted site"


@server.tool()
def submit_finding(change: str, verdict_for_change: str, reason: str, data_loss: str, proof: list[dict],
                   apps: list[str] | None = None,
                   downtime: dict[str, str] | None = None, downtime_source: str = "", fix: str = "",
                   fix_proof: list[dict] | None = None) -> str:
    """Answer for one change. verdict_for_change: safe, not safe or cannot tell.
    reason: at most two plain sentences: what happens and what is lost. Never mention what is not affected. data_loss: yes, no or unknown.
    proof: {"docs": resource type, "quote": exact text from get_docs}, {"url": page, "quote": exact text from get_page} and
    {"file": path inside the code folder, starting with the repository name, "line": number,
    "quote": exact text on that line}.
    apps: those that go down, lose data or cannot work while it is down; only names listed under apps in get_changes.
    downtime: for each app in apps, a plausible length as {app name: length}, or 'none'.
    downtime_source: what the estimates rest on and what you assumed.
    fix: for not safe, what the author should change in the code or the rollout so the change is safe, in one to three plain sentences.
    fix_proof: docs or page quotes, like in proof, that support the change you suggest; required with fix.
    safe and not safe need a docs or page quote, for an update one about a changed setting; safe also needs a code line,
    no apps and data_loss 'no'. Not safe for a change that destroys the resource needs no docs quote: the report states
    what the plan does. Leave out quotes that do not support your answer."""
    finding = {"change": change, "verdict": verdict_for_change, "reason": reason, "data_loss": data_loss,
               "proof": proof, "apps": apps or [],
               "downtime": downtime or {}, "downtime_source": downtime_source, "fix": fix, "fix_proof": fix_proof or []}
    findings.append(finding)
    errors = verdict.check_finding(finding, load(), args.repos, args.docs_site)
    return "rejected: " + "; ".join(errors) if errors else "accepted"


@server.tool()
def get_verdict() -> str:
    """The final report, including rejected attempts."""
    return verdict.report(verdict.decide(load(), findings, args.repos, args.docs_site))


def parser(description):
    """The options that say what to review, shared with agent.py."""
    options = argparse.ArgumentParser(description=description)
    options.add_argument("--plans", required=True)
    options.add_argument("--before")
    options.add_argument("--repos", required=True,
                         help="folder with one subfolder per repository, the Terraform one holding the change")
    options.add_argument("--deploy", action="append", default=[], help="repository in --repos that deploys apps")
    options.add_argument("--docs-site", action="append", default=[],
                         help="host whose pages count as official docs, for example docs.aws.amazon.com")
    return options


if __name__ == "__main__":
    args = parser(__doc__).parse_args()
    server.run()
