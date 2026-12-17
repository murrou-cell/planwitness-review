"""Run one review: send the AI the tools, run what it asks for, then print the verdict the code works out."""
import asyncio
import json
import sys

import apps
import providers
import server

TASK = "Review the planned change."
READING = "\nRead the code with list_files, search_code and read_file. Paths start with the repository name."
TURNS = 60
PAGE = 400
LOGGED = 200
WHY = 1000


def list_files() -> str:
    """Every file you may read in the code folder."""
    return "\n".join(name for name, _ in apps.files(server.args.repos))


def read_file(path: str, start: int = 1) -> str:
    """A file with line numbers, 400 lines from line start."""
    # Looked up in the list of allowed files, so no path can lead outside the code folder.
    found = dict(apps.files(server.args.repos)).get(path)
    text = apps.text_of(found) if found else None
    if text is None:
        return f"no such readable file: {path}"
    lines = text.splitlines()
    first = max(start, 1) - 1
    shown = [f"{number}: {line}" for number, line in enumerate(lines[first:first + PAGE], first + 1)]
    if first + PAGE < len(lines):
        shown.append(f"({len(lines)} lines in all; continue with start={first + PAGE + 1})")
    return "\n".join(shown)


def search_code(text: str) -> str:
    """Lines in the code folder that contain the text, ignoring case, as file:line: content."""
    wanted = text.lower()
    hits = [f"{name}:{number}: {line.strip()[:200]}"
            for name, number, line in apps.lines(server.args.repos) if wanted in line.lower()]
    more = [f"({len(hits) - PAGE} more; search for something longer)"] if len(hits) > PAGE else []
    return "\n".join(hits[:PAGE] + more) or "no match"


for tool in (list_files, read_file, search_code):
    server.server.tool()(tool)


def run_tool(name, arguments):
    """(text, failed). A failed call goes back to the AI so it can correct itself."""
    if arguments is None:
        return "the arguments are not a JSON object", True
    try:
        result = asyncio.run(server.server.call_tool(name, arguments))
    except Exception as error:
        return str(error), True
    return "\n".join(part.text for part in result.content), bool(result.is_error)


def log_call(name, arguments, text, failed):
    """One line per call on stderr, so a run shows what the AI looked at; the report stays on stdout."""
    outcome = "failed" if failed else "rejected" if text.startswith("rejected:") else "ok"
    if outcome != "ok":
        # The reason, on the same line so that review.py passes it on.
        outcome = f"{outcome}: {' '.join(text.removeprefix('rejected:').split())[:WHY]}"
    print(f"tool {name} {json.dumps(arguments)[:LOGGED]} -> {outcome}", file=sys.stderr, flush=True)


def converse(chat):
    for turn in range(TURNS):
        calls = chat.ask()
        if not calls:
            if turn == 0:
                raise RuntimeError("the model called no tool; check that it supports tool calls")
            break
        results = []
        for call, name, arguments in calls:
            text, failed = run_tool(name, arguments)
            log_call(name, arguments, text, failed)
            results.append((call, text, failed))
        chat.reply(results)


def main():
    parser = server.parser(__doc__)
    parser.add_argument("--provider", required=True, choices=providers.PROVIDERS)
    parser.add_argument("--model", required=True)
    server.args = parser.parse_args()
    tools = asyncio.run(server.server.list_tools())
    try:
        converse(providers.PROVIDERS[server.args.provider](
            server.args.model, server.INSTRUCTIONS + READING, TASK, tools))
    except Exception as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        raise SystemExit(2)
    # Worked out here, so nothing the AI writes can change the verdict.
    print(server.get_verdict())


if __name__ == "__main__":
    main()
