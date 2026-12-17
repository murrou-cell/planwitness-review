import sys
import tempfile
import unittest
from pathlib import Path

import boto3
from moto import mock_aws

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import fetch  # noqa: E402


@mock_aws
class Fetch(unittest.TestCase):
    def setUp(self):
        self.s3 = boto3.client("s3", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
        self.s3.create_bucket(Bucket="plans")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name) / "plans"
        self.before = Path(temp.name) / "before"

    def put(self, key, body="{}"):
        self.s3.put_object(Bucket="plans", Key=key, Body=body)

    def test_fetches_one_file_per_stack_for_the_commit_only(self):
        self.put("runs/org/infra/abc/plans/network.json", '{"a": 1}')
        self.put("runs/org/infra/abc/plans/data.json")
        self.put("runs/org/infra/def/plans/other.json")
        plans, before = fetch.fetch(self.s3, "plans", "org/infra", "abc", self.out)
        self.assertEqual(plans, ["data", "network"])
        self.assertEqual(before, [])
        self.assertEqual((self.out / "network.json").read_text(), '{"a": 1}')
        self.assertFalse((self.out / "other.json").exists())

    def test_a_commit_that_is_a_prefix_of_another_is_not_mixed_in(self):
        self.put("runs/org/infra/abc/plans/network.json")
        self.put("runs/org/infra/abcd/plans/secret.json")
        plans, _ = fetch.fetch(self.s3, "plans", "org/infra", "abc", self.out)
        self.assertEqual(plans, ["network"])

    def test_missing_plans_fail(self):
        self.put("runs/org/infra/abc/before/network.json")
        with self.assertRaises(fetch.FetchError):
            fetch.fetch(self.s3, "plans", "org/infra", "abc", self.out)

    def test_ignores_nested_and_non_json_objects(self):
        self.put("runs/org/infra/abc/plans/network.json")
        self.put("runs/org/infra/abc/plans/network.tfplan")
        self.put("runs/org/infra/abc/plans/sub/deep.json")
        plans, _ = fetch.fetch(self.s3, "plans", "org/infra", "abc", self.out)
        self.assertEqual(plans, ["network"])

    def test_base_plans_come_with_before_out(self):
        self.put("runs/org/infra/abc/plans/network.json")
        self.put("runs/org/infra/abc/before/network.json", '{"b": 1}')
        _, before = fetch.fetch(self.s3, "plans", "org/infra", "abc", self.out, self.before)
        self.assertEqual(before, ["network"])
        self.assertEqual((self.before / "network.json").read_text(), '{"b": 1}')

    def test_oversized_plan_is_refused(self):
        self.put("runs/org/infra/abc/plans/network.json", "x" * 20)
        original = fetch.MAX_BYTES
        fetch.MAX_BYTES = 10
        self.addCleanup(setattr, fetch, "MAX_BYTES", original)
        with self.assertRaises(fetch.FetchError):
            fetch.fetch(self.s3, "plans", "org/infra", "abc", self.out)

    def test_base_plans_can_belong_to_another_commit(self):
        self.put("runs/org/infra/abc/plans/network.json")
        self.put("runs/org/infra/base/before/network.json", '{"b": 2}')
        _, before = fetch.fetch(self.s3, "plans", "org/infra", "abc", self.out, self.before, "base")
        self.assertEqual(before, ["network"])

    def test_missing_base_plans_are_an_error_when_asked_for(self):
        self.put("runs/org/infra/abc/plans/network.json")
        with self.assertRaises(fetch.FetchError):
            fetch.fetch(self.s3, "plans", "org/infra", "abc", self.out, self.before)

    def test_wait_returns_when_every_expected_stack_is_there(self):
        self.put("runs/org/infra/abc/plans/network.json")
        self.put("runs/org/infra/abc/plans/data.json")
        fetch.wait_for(self.s3, "plans", "org/infra", "abc", ["data", "network"], 5, pause=0)

    def test_wait_times_out_naming_the_missing_stack(self):
        self.put("runs/org/infra/abc/plans/network.json")
        with self.assertRaises(fetch.FetchError) as caught:
            fetch.wait_for(self.s3, "plans", "org/infra", "abc", ["data", "network"], 0, pause=0)
        self.assertIn("data", str(caught.exception))
        self.assertNotIn("network", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
