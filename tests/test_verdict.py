import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "reviewer"))
import verdict  # noqa: E402

PAGE = {"version": "1.0.0", "text": "Tags can be changed at any time.\nChanging the size restarts the database."}
DOCS = {"docs": "db", "quote": "Tags can be changed at any time."}
CODE = {"file": "app.py", "line": 2, "quote": "DB_HOST"}


def result(complete=True, not_traced=()):
    changed = [{"stack": "database", "resource": name, "type": "db", "provider": "p", "used_by_complete": complete}
               for name in ("db.a", "db.b")]
    return {"changes": changed, "not_traced": list(not_traced)}


class VerdictTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = folder.name
        Path(self.repo, "app.py").write_text("import os\nHOST = os.environ['DB_HOST']\n")
        patch = mock.patch("verdict.docs.get", lambda provider, kind: PAGE if kind == "db" else None)
        patch.start()
        self.addCleanup(patch.stop)

    def finding(self, name="db.a", answer="safe", **extra):
        base = {"change": f"database {name}", "verdict": answer, "data_loss": "no",
                "reason": "only a tag changes",
                "proof": [dict(DOCS), dict(CODE)]}
        if answer == "not safe":
            base["fix"], base["fix_proof"] = "take a final snapshot first", [dict(DOCS)]
        return {**base, **extra}

    def decide(self, findings, **kwargs):
        return verdict.decide(result(**kwargs), findings, self.repo)["verdict"]

    def test_safe_only_when_every_change_is_proven_safe(self):
        self.assertEqual(self.decide([self.finding("db.a"), self.finding("db.b")]), "safe")

    def test_a_suggested_change_needs_a_docs_quote_and_the_report_shows_it(self):
        outcome = verdict.decide(result(), [self.finding("db.a", "not safe"), self.finding("db.b")], self.repo)
        self.assertIn("what to change: take a final snapshot first", verdict.report(outcome))
        for support in ([], [dict(CODE)], [{"docs": "db", "quote": "this sentence is not in the docs at all"}]):
            with self.subTest(support=support):
                finding = self.finding("db.a", "not safe", fix_proof=support)
                self.assertTrue(verdict.check_finding(finding, result(), self.repo))
        no_fix = self.finding("db.a", "not safe", fix="", fix_proof=[])
        outcome = verdict.decide(result(), [no_fix, self.finding("db.b")], self.repo)
        self.assertIn("what to change: no documented change found", verdict.report(outcome))

    def test_a_fix_may_not_name_a_setting_that_nothing_has(self):
        page = {"version": "1", "text": PAGE["text"] + "\n* `snapshot_id` - Restore from this."}
        with mock.patch("verdict.docs.get", lambda provider, kind: page if kind == "db" else None):
            for fix, unknown in (("Set snapshot_id and keep DB_HOST.", None),
                                 ("Set db_snapshot_id first.", "db_snapshot_id"),
                                 ("Set snapshot_id_new first.", "snapshot_id_new")):
                with self.subTest(fix=fix):
                    errors = verdict.check_finding(self.finding(answer="not safe", fix=fix), result(), self.repo)
                    self.assertEqual([e.split(",")[0] for e in errors], [f"fix names {unknown}"] if unknown else [])
        Path(self.repo, "main.tf").write_text("variable \"db_name_prefix\" {}\n")
        finding = self.finding(answer="not safe", fix="Change db_name_prefix.")
        self.assertEqual(verdict.check_finding(finding, result(), self.repo), [])

    def test_a_rejected_attempt_is_hidden_once_a_later_one_is_accepted(self):
        bad = self.finding("db.a", proof=[dict(CODE)])
        outcome = verdict.decide(result(), [bad, self.finding("db.a"), self.finding("db.b")], self.repo)
        self.assertNotIn("Rejected finding", verdict.report(outcome))
        outcome = verdict.decide(result(), [bad, self.finding("db.b")], self.repo)
        self.assertIn("Rejected finding for database db.a", verdict.report(outcome))

    def test_unanswered_change_is_cannot_tell(self):
        self.assertEqual(self.decide([self.finding("db.a")]), "cannot tell")

    def test_one_not_safe_wins(self):
        bad = self.finding("db.a", "not safe", apps=["api"], downtime={"api": "5-10 minutes"}, downtime_source="usual restart")
        self.assertEqual(self.decide([self.finding("db.a"), bad]), "not safe")

    def test_unknown_users_or_untraced_state_is_never_safe(self):
        both = [self.finding("db.a"), self.finding("db.b")]
        self.assertEqual(self.decide(both, complete=False), "cannot tell")
        self.assertEqual(self.decide(both, not_traced=["app: remote state"]), "cannot tell")

    def test_made_up_proof_is_rejected(self):
        for proof in ({"file": "nope.py", "line": 1, "quote": "DB_HOST"},
                      {"file": "app.py", "line": 9, "quote": "DB_HOST"},
                      {"file": "app.py", "line": 1, "quote": "DB_HOST"},
                      {"file": "../outside.py", "line": 1, "quote": "DB_HOST"},
                      {"docs": "db", "quote": "Changing the size never causes any downtime"},
                      {"docs": "made_up_type", "quote": "Changing the size restarts the database"},
                      "https://example.com/invented"):
            with self.subTest(proof=proof):
                finding = self.finding(proof=[dict(DOCS), dict(CODE), proof])
                self.assertTrue(verdict.check_finding(finding, result(), self.repo))

    def test_an_answer_needs_the_docs_and_safe_needs_code_too(self):
        for answer, proof in (("not safe", [CODE]), ("safe", [DOCS]), ("safe", [])):
            with self.subTest(answer=answer, proof=proof):
                finding = self.finding(answer=answer, proof=[dict(p) for p in proof])
                self.assertTrue(verdict.check_finding(finding, result(), self.repo))
        self.assertEqual(verdict.check_finding(self.finding(answer="cannot tell", proof=[]), result(), self.repo), [])

    def test_safe_is_allowed_for_a_replaced_resource_or_a_restart_when_the_code_shows_nothing_depends_on_it(self):
        replaced = result()
        replaced["changes"][0]["actions"] = ["delete", "create"]
        self.assertEqual(verdict.check_finding(self.finding(), replaced, self.repo), [])
        restart = self.finding(proof=[{"docs": "db", "quote": "Changing the size restarts the database"}, dict(CODE)])
        self.assertEqual(verdict.check_finding(restart, result(), self.repo), [])
        no_code = self.finding(proof=[{"docs": "db", "quote": "Changing the size restarts the database"}])
        self.assertTrue(verdict.check_finding(no_code, replaced, self.repo))

    def test_downtime_is_estimated_for_each_app_with_its_basis(self):
        def errors(downtime, answer="not safe", source="usual restart time"):
            finding = self.finding(answer=answer, apps=["api"], downtime=downtime, downtime_source=source)
            return verdict.check_finding(finding, result(), self.repo)
        self.assertEqual(errors({"api": "10-20 minutes"}), [])
        self.assertEqual(errors({"api": "none"}, source=""), [])
        for bad in ({}, {"api": "unknown"}, {"api": "5 minutes", "other": "1 minute"}, "10 minutes"):
            with self.subTest(downtime=bad):
                self.assertTrue(errors(bad))
        self.assertTrue(errors({"api": "10-20 minutes"}, source=""))
        self.assertEqual(errors({"api": "unknown"}, answer="cannot tell"), [])

    def test_reason_and_data_loss_are_required_and_reported(self):
        for extra in ({"reason": " "}, {"data_loss": "maybe"}, {"data_loss": "yes"}):
            with self.subTest(extra=extra):
                self.assertTrue(verdict.check_finding(self.finding(**extra), result(), self.repo))
        lost = self.finding(answer="not safe", data_loss="yes", reason="the database starts empty")
        text = verdict.report(verdict.decide(result(), [lost], self.repo))
        self.assertIn("Data loss: yes", text)
        self.assertIn("why: the database starts empty", text)

    def test_data_loss_is_unknown_while_a_change_is_unanswered(self):
        self.assertEqual(verdict.decide(result(), [self.finding("db.a")], self.repo)["data_loss"], "unknown")

    def test_only_known_apps_can_be_named(self):
        known = {**result(), "apps": {"shop-api": str(self.repo)}}
        named = self.finding(answer="not safe", apps=["compute aws_instance.api"],
                             downtime={"compute aws_instance.api": "none"})
        self.assertIn("unknown app", verdict.check_finding(named, known, self.repo)[0])
        self.assertEqual(verdict.check_finding(self.finding(apps=[]), known, self.repo), [])

    def test_no_data_loss_is_not_claimed_when_something_is_untraced(self):
        empty = {"changes": [], "not_traced": ["app: data.terraform_remote_state.database"]}
        self.assertEqual(verdict.decide(empty, [], self.repo)["data_loss"], "unknown")

    def test_an_update_needs_a_quote_about_a_changed_setting(self):
        text = "* `user_data` - Updates here stop and start it.\n* `size` - A new size restarts the database."
        updated = result()
        updated["changes"][0].update(actions=["update"], values={"size": [1, 2]})
        with mock.patch("verdict.docs.get", lambda provider, kind: {"version": "1", "text": text}):
            for quote, accepted in (("Updates here stop and start it.", False),
                                    ("A new size restarts the database.", True)):
                finding = self.finding(answer="not safe", proof=[{"docs": "db", "quote": quote}], fix="")
                self.assertEqual(not verdict.check_finding(finding, updated, self.repo), accepted)

    def test_a_page_counts_only_from_a_trusted_https_site(self):
        for url in ("http://docs.example.com/a", "https://evil.com/a", "https://docs.example.com.evil.com/a",
                    "https://docs.example.com/a?data=1"):
            with self.subTest(url=url):
                self.assertIsNone(verdict.docs.page(url, ("docs.example.com",)))
        proof = [{"url": "https://docs.example.com/a", "quote": "A new size restarts the database."}]
        finding = self.finding(answer="not safe", proof=proof)
        with mock.patch("verdict.docs.page", lambda url, sites: "A new size restarts the database."):
            self.assertEqual(verdict.check_finding(finding, result(), self.repo, ["docs.example.com"]), [])

    def test_the_plan_proves_a_destroy_and_the_report_states_it(self):
        replaced = result()
        replaced["changes"][0].update(actions=["delete", "create"], replaced_because=["storage_encrypted"])
        lost = self.finding(answer="not safe", data_loss="yes", proof=[], plan="nothing happens")
        text = verdict.report(verdict.decide(replaced, [lost], self.repo))
        self.assertIn("plan: destroyed, then created again (forced by storage_encrypted)", text)
        self.assertNotIn("nothing happens", text)
        self.assertTrue(verdict.check_finding(self.finding(proof=[dict(CODE)]), replaced, self.repo))

    def test_report_carries_the_advice_line(self):
        self.assertIn(verdict.ADVICE, verdict.report(verdict.decide(result(), [], self.repo)))


if __name__ == "__main__":
    unittest.main()
