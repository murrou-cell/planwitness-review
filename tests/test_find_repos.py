import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import find_repos  # noqa: E402
import related  # noqa: E402

PLANS = {"database": {"resource_changes": [{
    "mode": "managed", "address": "aws_db_instance.orders",
    "change": {"before": {"identifier": "shop-orders"}, "after": {"identifier": "shop-orders", "disk": "/dev/sda1"}}}]}}
CODE = {"shop-api": "DB = 'shop-orders'\n", "website": "mount /dev/sda1\n", "shop-deploy": "nothing\n"}


def fake_clone(name, target):
    target.mkdir()
    (target / "app.py").write_text(CODE[name])


class FindRepos(unittest.TestCase):
    def find(self, **settings):
        out = Path(tempfile.mkdtemp()) / "repos"
        config = dict(related.load_config(), **settings)
        picked, searched = find_repos.find(PLANS, list(CODE), out, config, fake_clone)
        return picked, searched, sorted(p.name for p in out.iterdir())

    def test_only_matching_repositories_and_the_deployment_one_are_kept(self):
        picked, searched, kept = self.find(deploy=["shop-deploy"])
        self.assertEqual((list(picked), searched, kept), (["shop-api"], 3, ["shop-api", "shop-deploy"]))

    def test_an_excluded_repository_is_never_cloned(self):
        picked, searched, kept = self.find(exclude=["shop-*"])
        self.assertEqual((picked, searched, kept), ({}, 1, []))

    def test_too_many_repositories_or_a_missing_one_is_an_error(self):
        with self.assertRaises(find_repos.FindError):
            find_repos.find(PLANS, [f"r{n}" for n in range(101)], Path("unused"), related.load_config(), fake_clone)
        with self.assertRaises(find_repos.FindError):
            self.find(deploy=["gone"])

    def test_a_user_account_includes_private_repositories_only_for_its_owner(self):
        def fetch(path):
            if path.startswith("orgs/"):
                raise urllib.error.HTTPError(path, 404, "Not Found", None, None)
            if path == "user":
                return {"login": "Me"}
            if not path.endswith("page=1"):
                return []
            name = "private-too" if path.startswith("user/repos?affiliation=owner&") else "public"
            return [{"name": name, "fork": False, "archived": False}, {"name": "b", "fork": True, "archived": False}]
        self.assertEqual(find_repos.list_repos("me", fetch), ["private-too"])
        self.assertEqual(find_repos.list_repos("other", fetch), ["public"])


if __name__ == "__main__":
    unittest.main()
