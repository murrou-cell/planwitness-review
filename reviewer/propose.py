"""Suggest which repositories of a GitHub organisation relate to these plans. It only prints; nothing is configured for you."""
import argparse
import json
import os
import re
import time
import urllib.parse
import urllib.request

import changes

MIN_LENGTH = 6   # shorter terms match half the organisation
MAX_TERMS = 30   # code search allows about 10 requests a minute, so the search is capped


def github_search(org, term):
    """Names of the repositories of org whose code contains term."""
    query = urllib.parse.quote(f'"{term}" org:{org}')
    request = urllib.request.Request(f"https://api.github.com/search/code?q={query}&per_page=50",
                                     headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                                              "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return {item["repository"]["name"] for item in json.load(response)["items"]}


NOISE = re.compile(r"^(\d[\d./:\-T]*Z?|arn:.*|(ami|sg|subnet|vpc|acl|rtb|igw|i|vol|eni)-[0-9a-f]{6,}|/dev/.*)$")


GENERATED = re.compile(r"^(ec2|ip)-\d|\.compute\.|^db-[0-9A-Z]{20,}$")


def worth_searching(term):
    """Addresses, ids, ARNs, setting names and generated hostnames are shared by chance; a name both sides hold is not."""
    return (len(term) >= MIN_LENGTH and not NOISE.match(term) and not re.fullmatch(r"[\d.:/\-]+", term)
            and not re.fullmatch(r"[a-z0-9]+(_[a-z0-9]+)+", term) and not GENERATED.search(term))


def propose(plans, org, search=github_search, pause=6.5):
    """{repository: the terms found in it}, most terms first."""
    terms = sorted({t for held in changes.resource_terms(plans).values() for t in held if worth_searching(t)},
                   key=lambda t: (-len(t), t))
    found = {}
    for number, term in enumerate(terms[:MAX_TERMS]):
        if number and pause:
            time.sleep(pause)
        for repo in search(org, term):
            found.setdefault(repo, []).append(term)
    return dict(sorted(found.items(), key=lambda item: -len(item[1])))


def suggestion(found):
    lines = ["# Suggested, not applied: read it, then copy what is right into reviewer.yml.", "include:"]
    lines += [f"  - {repo}   # {len(terms)} matches, e.g. {', '.join(terms[:3])}" for repo, terms in found.items()]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plans", help="folder with one <stack>.json per stack")
    parser.add_argument("--org", required=True)
    args = parser.parse_args()
    print(suggestion(propose(changes.load(args.plans), args.org)))
