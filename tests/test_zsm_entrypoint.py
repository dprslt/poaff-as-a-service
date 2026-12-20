import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "poaff_bpa" / "src"))

from zsm.entrypoint import has_invalid_skips, prepare_zsm_inputs  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "stac_zsm_sample.kml"


class PrepareZsmInputsTest(unittest.TestCase):
    def test_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, summary = prepare_zsm_inputs(
                Path(tmp) / "input",
                Path(tmp) / "output",
                {"POAFF_ZSM": "0"},
            )
            self.assertIsNone(path)
            self.assertEqual(summary["status"], "skipped")
            self.assertEqual(summary["ids"], [])
            summary_file = Path(tmp) / "output" / "zsm-summary.json"
            self.assertTrue(summary_file.exists())
            self.assertEqual(
                json.loads(summary_file.read_text(encoding="utf-8"))["status"],
                "skipped",
            )

    def test_local_kml(self):
        with tempfile.TemporaryDirectory() as tmp:
            input_dir = Path(tmp) / "input"
            output_dir = Path(tmp) / "output"
            path, summary = prepare_zsm_inputs(
                input_dir,
                output_dir,
                {"POAFF_ZSM_KML": str(FIXTURE)},
            )
            self.assertEqual(summary["status"], "ok")
            self.assertEqual(summary["count"], 2)
            self.assertEqual(
                summary["ids"], ["LFZSMDSTAC2996", "LFZSMDSTAC5991"]
            )
            self.assertEqual(summary["source"], "file")
            self.assertEqual(summary["required"], False)
            self.assertIsNotNone(path)
            self.assertTrue(Path(path).exists())
            self.assertTrue((input_dir / "zsm_aixm45.xml").exists())
            self.assertTrue((output_dir / "zsm-summary.json").exists())

    def test_required_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, summary = prepare_zsm_inputs(
                Path(tmp) / "input",
                Path(tmp) / "output",
                {
                    "POAFF_ZSM_KML": str(Path(tmp) / "missing.kml"),
                    "POAFF_ZSM_REQUIRED": "true",
                },
            )
            self.assertIsNone(path)
            self.assertEqual(summary["status"], "failed")
            self.assertEqual(summary["required"], True)
            self.assertEqual(summary["ids"], [])
            self.assertIn("error", summary)

    def test_file_source_requires_kml(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, summary = prepare_zsm_inputs(
                Path(tmp) / "input",
                Path(tmp) / "output",
                {"POAFF_ZSM_SOURCE": "file"},
            )
            self.assertIsNone(path)
            self.assertEqual(summary["status"], "failed")
            self.assertIn("POAFF_ZSM_KML", summary["error"])

    def test_invalid_skips(self):
        self.assertTrue(
            has_invalid_skips({"skipped": [{"id": "1", "kind": "invalid"}]})
        )
        self.assertTrue(has_invalid_skips({"skipped": [{"id": "1"}]}))
        self.assertFalse(
            has_invalid_skips({"skipped": [{"id": "1", "kind": "inactive"}]})
        )
        self.assertFalse(has_invalid_skips({"skipped": []}))
        self.assertFalse(has_invalid_skips({}))


if __name__ == "__main__":
    unittest.main()
