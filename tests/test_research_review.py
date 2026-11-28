from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

from scripts import research_review as review


class ResearchReviewTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.status = self.root / "status.json"
        self.proposal = {"candidates": [{"id": "lower-churn-v2", "rule": "calm",
                                         "entry_ratio": 0.6, "exit_ratio": 1.5, "hold_hours": 120,
                                         "rationale": "Persistent low volatility may let drift exceed fixed costs."}]}
        with closing(sqlite3.connect(self.root / "cycle.sqlite3")) as db:
            db.execute("CREATE TABLE seen_rules (id, rule, entry_ratio, exit_ratio, hold_hours)")

    def replenishment(self):
        review.save(self.status, {"phase": "replenishment_required", "library_sequence": 2})

    def test_idle_and_two_model_handoff_with_restart_recovery(self):
        review.save(self.status, {"phase": "screening"})
        model = Mock(side_effect=[self.proposal, {"decision": "approve", "reason": "Mechanism and falsifier are distinct."}])
        self.assertEqual(review.tick(self.root, model, 10)["state"], "idle")
        review.save(self.status, {"phase": "monitoring"})
        self.assertEqual(review.tick(self.root, model, 11)["state"], "idle")
        model.assert_not_called()

        self.replenishment()
        inbox = self.root / "next-library.json"
        review.save(inbox, {"sequence": 3, "reviewer": "Astra", "candidates": []})
        self.assertEqual(review.tick(self.root, model, 20)["state"], "pending")
        self.assertEqual(review.load(inbox)["candidates"], [])
        self.assertEqual(review.tick(self.root, model, 30)["state"], "handoff_ready")
        document = review.load(inbox)
        self.assertEqual(document["sequence"], 3)
        self.assertEqual(document["candidates"], self.proposal["candidates"])
        self.assertEqual(document["reviewer"], "Astra")
        record = review.load(self.root / document["review_reference"])
        self.assertEqual([call["model"] for call in record["calls"]], [review.PROPOSER, review.REVIEWER])
        self.assertEqual([call.args[0] for call in model.call_args_list], ["propose", "judge_proposal"])
        inbox.unlink()
        self.assertEqual(review.tick(self.root, model, 40)["state"], "handoff_ready")
        self.assertEqual(review.load(inbox), document)
        inbox.write_bytes(b'{"sequence":3,"candidates":')
        self.assertEqual(review.tick(self.root, model, 50)["state"], "handoff_ready")
        self.assertEqual(review.load(inbox), document)
        self.assertEqual(model.call_count, 2)

    def test_invalid_candidate_never_reaches_judge_and_call_budget_survives_rescans(self):
        self.replenishment()
        self.proposal["candidates"][0]["hold_hours"] = 180
        model = Mock(return_value=self.proposal)
        first = review.tick(self.root, model, 1)
        self.assertEqual(first["state"], "retry_wait")
        self.assertEqual(review.tick(self.root, model, first["retry_at"] - 1)["state"], "retry_wait")
        self.assertEqual(model.call_count, 1)

        for attempts in range(1, review.MAX_CALLS):
            first = review.tick(self.root, model, first["retry_at"])
            self.assertEqual(first["calls"], attempts + 1)
        self.assertEqual(first["state"], "backoff")
        self.assertEqual(review.tick(self.root, model, first["retry_at"] - 1)["state"], "backoff")
        self.assertEqual(model.call_count, review.MAX_CALLS)
        first = review.tick(self.root, model, first["retry_at"])
        self.assertEqual(first["state"], "backoff")
        self.assertEqual(first["calls"], review.MAX_CALLS + 1)
        self.assertTrue(all(call.args[0] == "propose" for call in model.call_args_list))
        self.assertFalse((self.root / "next-library.json").exists())

    def test_evidence_review_is_bound_to_both_frozen_stages(self):
        evidence_dir = self.root / "evidence"
        evidence_dir.mkdir()

        def freeze(stage, previous=None):
            confirmation = stage == "confirmation"
            report = {"schema_version": 1, "stage": stage, "decision": "PASS", "cohort": 2, "library_sequence": 1,
                      "candidate": self.proposal["candidates"][0], "screening_evidence_sha256": previous,
                      "study_sha256": "a" * 64, "observations_sha256": "b" * 64, "capture_sha256": ["c" * 64],
                      "start_utc": "2027-01-16T00:00:00Z" if confirmation else "2027-01-01T00:00:00Z",
                      "end_exclusive_utc": "2027-04-10T00:00:00Z" if confirmation else "2027-01-15T00:00:00Z",
                      "scored_at_utc": "2027-04-10T00:00:00Z", "first_frozen_open_utc": "2026-12-20T00:00:00Z",
                      "source_url": "https://api.kraken.com/0/public/OHLC", "observed_candles": 506,
                      "warmup_candles": 170, "modeled_fee_each_side": 0.008, "modeled_adverse_price_each_side": 0.001,
                      "revisions": 0, "missing_hour_opens_utc": [], "checks": {"enough_natural_closes": True},
                      "results": {"strategy": {"stressed": {"profit_usd": 10}, "shadow_orders": []}},
                      "subblocks": [{"cleared_margin": True}]}
            raw = review.encoded(report).encode()
            digest = hashlib.sha256(raw).hexdigest()
            (evidence_dir / f"{digest}.json").write_bytes(raw)
            return digest

        screening = freeze("screening")
        evidence = freeze("confirmation", screening)
        review.save(self.status, {"phase": "review_required", "pending_evidence_sha256": evidence,
                                  "candidate": self.proposal["candidates"][0]["id"], "cohort": 2, "library_sequence": 1})
        review.save(self.root / "review.json", {"decision": "approve", "evidence_sha256": evidence})
        (evidence_dir / f"{screening}.json").write_bytes(b'{"stage":"screening"}')
        model = Mock(return_value={"decision": "reject", "reason": "Confirmation relied on one volatility regime."})
        result = review.tick(self.root, model, 10)
        self.assertEqual(result["state"], "retry_wait")
        model.assert_not_called()
        freeze("screening")
        self.assertEqual(review.tick(self.root, model, result["retry_at"])["state"], "handoff_ready")
        document = review.load(self.root / "review.json")
        self.assertEqual(document["decision"], "reject")
        self.assertEqual(document["evidence_sha256"], evidence)
        review.save(self.root / "review.json", {**document, "decision": "approve"})
        self.assertEqual(review.tick(self.root, model, result["retry_at"] + 1)["state"], "handoff_ready")
        self.assertEqual(review.load(self.root / "review.json"), document)
        model.assert_called_once()
        stage, payload = model.call_args.args
        self.assertEqual(stage, "judge_evidence")
        self.assertEqual(payload["screening_sha256"], screening)
        self.assertEqual(payload["confirmation_sha256"], evidence)
        self.assertNotIn("shadow_orders", payload["confirmation"]["results"]["strategy"])
        self.assertEqual(payload["confirmation"]["subblocks"], [{"cleared_margin": True}])

    def test_unexpected_tool_event_cannot_produce_a_handoff(self):
        log = self.root / "events.jsonl"
        log.write_text('{"type":"item.started","item":{"type":"command_execution"}}\n'
                       '{"type":"turn.completed"}\n', encoding="ascii")
        with self.assertRaisesRegex(ValueError, "tool event"):
            review.allowlisted_events(log)


if __name__ == "__main__":
    unittest.main()
