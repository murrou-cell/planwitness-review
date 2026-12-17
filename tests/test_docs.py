import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "reviewer"))
import docs  # noqa: E402


class SearchTest(unittest.TestCase):
    def test_only_pages_on_trusted_sites_are_returned(self):
        pages = ["https://docs.aws.amazon.com/a.html", "https://elsewhere.example.com/b", "http://docs.aws.amazon.com/c"]
        reply = json.dumps({"content": {"result": [{"title": url, "url": url, "context": "x" * 900} for url in pages]}})
        found = docs.search_results(reply, ("docs.aws.amazon.com",))
        self.assertEqual([r["url"] for r in found], pages[:1])
        self.assertEqual(len(found[0]["about"]), 300)


if __name__ == "__main__":
    unittest.main()
