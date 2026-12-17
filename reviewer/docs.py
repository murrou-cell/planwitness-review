"""Official docs: resource pages from the Terraform Registry, pages on sites you trust, and AWS's docs search."""
import functools
import html.parser
import json
import re
import urllib.parse
import urllib.request

from mcp import Client

REGISTRY = "https://registry.terraform.io"
# AWS's public documentation server; it needs no account.
AWS_SEARCH = "https://knowledge-mcp.global.api.aws"
AWS_DOCS = "docs.aws.amazon.com"
PROVIDER = re.compile(r"registry\.terraform\.io/([\w-]+)/([\w-]+)")
BLOCK_TAGS = {"p", "li", "div", "tr", "dt", "dd", "pre", "br", "h1", "h2", "h3", "h4", "h5", "h6"}


class PageText(html.parser.HTMLParser):
    """The readable text of a web page, with a blank line between paragraphs."""

    def __init__(self):
        super().__init__()
        self.parts, self.skipping = [], 0

    def handle_starttag(self, tag, attrs):
        self.skipping += tag in ("script", "style")
        if tag in BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        self.skipping -= tag in ("script", "style")
        if tag in BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        if not self.skipping:
            self.parts.append(re.sub(r"\s+", " ", data))


def blocks(text):
    """Paragraphs and list entries, so a quote can be tied to what it is about."""
    return re.split(r"\n\s*\n|\n(?=\s*[*-] )", text)


def trusted(url, sites):
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and parts.netloc in sites and not parts.query


@functools.cache
def page(url, sites):
    """Text of a page on a trusted site, or None. A redirect must stay on those sites."""
    if not trusted(url, sites):
        return None

    class Redirects(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, request, fp, code, msg, headers, new_url):
            if not trusted(new_url, sites):
                return None
            return super().redirect_request(request, fp, code, msg, headers, new_url)

    with urllib.request.build_opener(Redirects).open(url, timeout=30) as response:
        reader = PageText()
        reader.feed(response.read(2_000_000).decode(errors="replace"))
    return "".join(reader.parts)


@functools.cache
def fetch(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.load(response)


def get(provider, resource_type):
    """{version, text} of the latest docs for one resource type, or None if the registry has none."""
    match = PROVIDER.fullmatch(provider or "")
    if not match:
        return None
    namespace, name = match.groups()
    listing = fetch(f"{REGISTRY}/v1/providers/{namespace}/{name}")
    for doc in listing["docs"]:
        # Most providers drop their own prefix from the page name.
        if (doc["category"], doc["language"]) == ("resources", "hcl") and resource_type in (
                doc["slug"], f"{name}_{doc['slug']}"):
            page = fetch(f"{REGISTRY}/v2/provider-docs/{int(doc['id'])}")
            return {"version": listing["version"], "text": page["data"]["attributes"]["content"]}
    return None


def search_results(reply, sites):
    """The pages in a search reply that are on a trusted site."""
    found = json.loads(reply)["content"]["result"]
    return [{"title": r["title"], "url": r["url"], "about": r.get("context", "")[:300]}
            for r in found if trusted(r["url"], sites)]


async def search_aws(query, sites):
    async with Client(AWS_SEARCH) as client:
        reply = await client.call_tool("aws___search_documentation", {"search_phrase": query, "limit": 10})
    if reply.is_error:
        raise OSError(reply.content[0].text[:200])
    return search_results(reply.content[0].text, sites)
