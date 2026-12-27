"""Stage 96: benchmark summary and canonical Genesis digest registry checks."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import predictive_benchmark as pb, genesis_predictive as gp


class TestStage96Benchmark(unittest.TestCase):
    def test_summary_handles_none_calibration_and_classes(self):
        rows = [
            {"model": "movement_rule", "solution_class": "deterministic_rule", "accuracy": 1.0,
             "mean_manhattan": 0.0, "fit_ms": 1.0, "eval_ms": 2.0, "checkpoint_bytes": 100,
             "mean_confidence": 1.0, "calibration_gap": 0.0},
            {"model": "genesis_hybrid_v3", "solution_class": "hybrid_validation_selected", "accuracy": 0.9,
             "mean_manhattan": 0.1, "fit_ms": 3.0, "eval_ms": 4.0, "checkpoint_bytes": 200,
             "mean_confidence": 1.0, "calibration_gap": None},
        ]
        s = pb.summarise_records(rows)
        self.assertEqual(s["movement_rule"]["solution_class"], "deterministic_rule")
        self.assertIsNone(s["genesis_hybrid_v3"]["calibration_gap"])
        self.assertAlmostEqual(s["genesis_hybrid_v3"]["mean_exact_accuracy"], 0.9)

    def test_canonical_restored_revision_digest_registered(self):
        self.assertEqual(gp.QUALIFIED_SOURCE_DIGESTS["6ca94ba74d3d509bcb7a83a0235bc7e7443f48f4"],
                         "sha256:3ed082cd5b8eb8ba1d83156cbc69a13f5dcb8f5af5a48beb5c9e5610fafb0750")
        self.assertIn("76b4d3506f7190d86a1a5515358cb2b95a4cd3ba", gp.QUALIFIED_SOURCE_DIGESTS)
