import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "reviewer"))
import apps  # noqa: E402


class AppsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "shop-api"
        self.folder.mkdir()
        (self.folder / "app.py").write_text('host = os.environ["DB_HOST"]\nqueue = "shop-orders-v2"\n')
        (self.folder / ".env").write_text("DB_HOST=secret\n")

    def test_repos_without_terraform_are_apps_named_like_their_folder(self):
        infra = self.folder.parent / "shop-infra" / "network"
        infra.mkdir(parents=True)
        (infra / "main.tf").write_text('provider "aws" {}\n')
        self.assertEqual(list(apps.load(self.folder.parent)), ["shop-api"])

    def test_terms_keep_names_and_skip_plain_words(self):
        held = apps.terms({"engine": "postgres", "identifier": "shop-orders", "env": {"DB_HOST": "x"}})
        self.assertEqual(held, {"shop-orders", "DB_HOST"})

    def test_only_whole_matches_in_visible_files(self):
        found = apps.find(apps.load(self.folder.parent), {"s db.a": {"shop-orders", "DB_HOST"}})
        self.assertEqual([(m["file"], m["line"], m["match"]) for m in found], [("app.py", 1, "DB_HOST")])

    def test_ci_files_are_read_and_listed_as_deployment(self):
        workflow = self.folder / ".github" / "workflows" / "deploy.yml"
        workflow.parent.mkdir(parents=True)
        workflow.write_text("run: get /shop/api/db_host\n")
        found = apps.find(apps.load(self.folder.parent), {"s p.a": {"/shop/api/db_host"}})
        self.assertEqual([m["file"] for m in found], [".github/workflows/deploy.yml"])
        self.assertEqual(apps.deployment(apps.load(self.folder.parent)),
                         {"shop-api": ["shop-api/.github/workflows/deploy.yml"]})

    def test_a_deployment_repo_is_not_an_app_and_its_files_belong_to_the_apps_they_name(self):
        deploy = self.folder.parent / "shop-deploy"
        deploy.mkdir()
        (deploy / "api.yaml").write_text("app: shop-api\nkey: /shop/api/url\n")
        (deploy / "other.yaml").write_text("key: /shop/api/url\n")
        known = apps.load(self.folder.parent, ["shop-deploy"])
        self.assertEqual(list(known), ["shop-api"])
        found = apps.find(known, {"s p.a": {"/shop/api/url"}}, self.folder.parent, ["shop-deploy"])
        self.assertEqual({(m["app"], m["file"]) for m in found}, {(None, "other.yaml"), ("shop-api", "api.yaml")})
        self.assertEqual(apps.deployment(known, self.folder.parent, ["shop-deploy"]),
                         {"shop-api": ["shop-deploy/api.yaml"]})

    def test_a_value_most_resources_share_is_not_a_match(self):
        resources = {f"s r.{n}": {"eu-central-1"} for n in range(8)}
        resources["s r.0"] = {"eu-central-1", "DB_HOST"}
        found = apps.find(apps.load(self.folder.parent), resources)
        self.assertEqual({m["match"] for m in found}, {"DB_HOST"})
        (self.folder / "region.txt").write_text("eu-central-1\n")
        self.assertEqual({m["match"] for m in apps.find(apps.load(self.folder.parent), resources)}, {"DB_HOST"})


if __name__ == "__main__":
    unittest.main()
