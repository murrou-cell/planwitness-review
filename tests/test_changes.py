import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "reviewer"))
import changes  # noqa: E402
import discover  # noqa: E402


def change(address, actions, before=None, after=None, previous=None, **extra):
    return {"address": address, "mode": "managed", "previous_address": previous,
            "change": {"actions": actions, "before": before, "after": after, **extra}}


def database(name, *resource_changes):
    """A stack with one database and an output that other stacks read."""
    return {"resource_changes": list(resource_changes), "configuration": {"root_module": {
        "resources": [{"address": f"db.{name}", "mode": "managed", "expressions": {}}],
        "outputs": {"host": {"expression": {"references": [f"db.{name}.host"]}}}}}}


def app(config=None):
    """A stack with one server that reads the database host from remote state."""
    return {
        "prior_state": {"values": {"root_module": {"resources": [
            {"type": "terraform_remote_state", "mode": "data", "address": "data.terraform_remote_state.database",
             "values": {"config": config or {"path": "../database/terraform.tfstate"}}}]}}},
        "configuration": {"root_module": {"resources": [{"address": "server.api", "mode": "managed", "expressions": {
            "env": {"references": ["data.terraform_remote_state.database.outputs.host"]}}}]}},
    }


RENAME = database("new", change("db.old", ["delete"], before={}), change("db.new", ["create"], after={}))
BEFORE = {"database": database("old"), "app": app()}


def by_resource(result):
    return {c["resource"]: c for c in result["changes"]}


class ChangesTest(unittest.TestCase):
    def test_user_in_another_stack_is_found(self):
        plans = {"database": database("old", change("db.old", ["delete", "create"])), "app": app()}
        self.assertEqual(by_resource(changes.get_changes(plans))["db.old"]["used_by"], ["app server.api"])

    def test_renamed_resource_keeps_its_users(self):
        result = by_resource(changes.get_changes({"database": RENAME, "app": app()}, BEFORE))
        self.assertEqual(result["db.old"]["used_by"], ["app server.api"])

    def test_without_before_plans_a_destroy_says_unknown(self):
        result = changes.get_changes({"database": RENAME, "app": app()})
        self.assertFalse(by_resource(result)["db.old"]["used_by_complete"])
        self.assertIn("UNKNOWN", changes.as_text(result))

    def test_moved_resource_keeps_its_users(self):
        plans = {"database": database("new", change("db.new", ["no-op"], previous="db.old")), "app": app()}
        result = changes.get_changes(plans, BEFORE)
        self.assertEqual(by_resource(result)["db.new"]["used_by"], ["app server.api"])

    def test_sensitive_values_are_hidden(self):
        plan = {"resource_changes": [change("db.old", ["update"], {"password": "hunter2"}, {"password": "hunter3"},
                                            before_sensitive={"password": True}, after_sensitive={"password": True})]}
        result = changes.get_changes({"database": plan})
        self.assertNotIn("hunter", str(result))

    def test_current_values_keep_zero_and_false(self):
        plan = {"resource_changes": [change("db.old", ["delete"], {"backups": 0, "multi_az": False, "note": ""})]}
        result = changes.get_changes({"database": plan})
        self.assertEqual(by_resource(result)["db.old"]["current"], {"backups": 0, "multi_az": False})

    def test_unmatched_remote_state_is_reported(self):
        result = changes.get_changes({"app": app({"key": "elsewhere/x.tfstate"})})
        self.assertEqual(result["not_traced"], ["app: data.terraform_remote_state.database"])

    def test_stacks_without_a_plan_are_reported(self):
        repos = Path(__file__).resolve().parent.parent / "github"
        old = {"resource_changes": [], "prior_state": {"values": {"root_module": {}}}}
        result = changes.get_changes({"network": old}, {"database": old}, repos)
        for expected in ("stack database: no plan received", "stack compute: no plan received",
                         "stack network: no plan from before the change"):
            self.assertIn(expected, result["not_traced"])
        new = changes.get_changes({"network": {"resource_changes": []}}, {})
        self.assertEqual(new["not_traced"], [])

    def test_demo_stacks_are_discovered_in_dependency_order(self):
        found = discover.stacks(Path(__file__).resolve().parent.parent / "github" / "shop-infra")
        self.assertEqual(discover.ordered(found), ["loyalty", "network", "database", "compute", "orders"])


if __name__ == "__main__":
    unittest.main()
