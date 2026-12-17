import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "reviewer"))
import propose  # noqa: E402

PLANS = {"database": {"resource_changes": [
    {"mode": "managed", "address": "aws_db_instance.orders",
     "change": {"actions": ["no-op"], "before": {"identifier": "shop-orders", "name": "db"}, "after": {}}}]}}


class Propose(unittest.TestCase):
    def test_repositories_are_ranked_by_matches_and_short_terms_are_skipped(self):
        asked = []

        def search(org, term):
            asked.append(term)
            return {"shop-api"} if term == "shop-orders" else set()

        found = propose.propose(PLANS, "acme", search=search, pause=0)
        self.assertEqual(found, {"shop-api": ["shop-orders"]})
        self.assertNotIn("db", asked)

    def test_the_suggestion_says_it_is_not_applied(self):
        text = propose.suggestion({"shop-api": ["shop-orders"]})
        self.assertIn("not applied", text)
        self.assertIn("  - shop-api", text)


if __name__ == "__main__":
    unittest.main()

    def test_addresses_ids_and_timestamps_are_not_searched(self):
        for noise in ("10.0.1.0/24", "54.214.8.221", "2026-12-07T13:14:16Z", "ami-12c6146b", "arn:aws:ec2:eu:1:vpc/vpc-1", "/dev/sda1"):
            self.assertFalse(propose.worth_searching(noise), noise)
        for good in ("/shop/api/db_host", "DB_HOST", "shop-orders"):
            self.assertTrue(propose.worth_searching(good), good)
