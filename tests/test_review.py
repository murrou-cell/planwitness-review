import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import review  # noqa: E402


def change(actions, mode="managed"):
    return {"mode": mode, "change": {"actions": actions}}


class HasState(unittest.TestCase):
    def has_state(self, *changes):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "stack.json").write_text(json.dumps({"resource_changes": list(changes)}))
            return review.has_state(Path(folder))

    def test_existing_resources_mean_there_is_state(self):
        self.assertTrue(self.has_state(change(["no-op"])))

    def test_everything_new_means_no_state_even_with_lookups(self):
        self.assertFalse(self.has_state(change(["create"]), change(["read"], mode="data")))


class PrepareReady(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repos = self.root / "repos"
        stack = self.repos / "infra" / "network"
        stack.mkdir(parents=True)
        (stack / "main.tf").write_text('provider "aws" {\n}\n')
        (stack / "secret.tfvars").write_text("x = 1")

    def plan(self, path, actions=("no-op",)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"format_version": "1.2", "resource_changes": [change(list(actions))]}))
        return path.parent

    def prepare(self, plans, before=None):
        folder = self.root / "work"
        review.prepare_ready(self.repos, plans, before, folder)
        return folder

    def test_plans_are_copied_and_kept_from_the_ai(self):
        plans = self.plan(self.repos / "infra" / "out" / "network.json")
        folder = self.prepare(plans)
        self.assertTrue((folder / "plans" / "network.json").is_file())
        self.assertFalse((folder / "before").exists())
        self.assertFalse((folder / "github" / "infra" / "out").exists())
        self.assertFalse((folder / "github" / "infra" / "network" / "secret.tfvars").exists())

    def test_a_wrongly_named_plan_is_refused(self):
        plans = self.plan(self.root / "plans" / "plan.json")
        with self.assertRaisesRegex(review.ReviewError, "matches no stack"):
            self.prepare(plans)

    def test_a_binary_plan_file_is_refused(self):
        plans = self.root / "plans"
        plans.mkdir()
        (plans / "network.json").write_bytes(b"PK\x03\x04\xff")
        with self.assertRaisesRegex(review.ReviewError, "not plan JSON"):
            self.prepare(plans)

    def test_a_plan_without_existing_resources_is_refused(self):
        plans = self.plan(self.root / "plans" / "network.json", actions=("create",))
        with self.assertRaisesRegex(review.ReviewError, "no existing resources"):
            self.prepare(plans)


class LastReport(unittest.TestCase):
    def test_a_tool_result_that_is_a_list_is_skipped(self):
        def result(content):
            return json.dumps({"message": {"content": [{"type": "tool_result", "content": content}]}})

        output = "\n".join([result(json.dumps({"result": "Verdict: NOT SAFE"})),
                            result(json.dumps({"result": [{"url": "https://docs.aws.amazon.com/a"}]}))])
        self.assertEqual(review.last_report(output), "Verdict: NOT SAFE")


if __name__ == "__main__":
    unittest.main()
