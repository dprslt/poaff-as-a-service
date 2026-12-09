import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "webserver"))

from poaff_release import (  # noqa: E402
    append_zsm_note,
    collect_release_files,
    rename_output_files,
    zsm_output_error,
    zsm_required_from_env,
)


class ZsmReleaseNoteTest(unittest.TestCase):
    def _write_summary(self, directory, summary):
        path = Path(directory) / "zsm-summary.json"
        path.write_text(json.dumps(summary), encoding="utf-8")

    def test_ok_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {
                    "status": "ok",
                    "count": 234,
                    "edition": "2026-11",
                    "generated_at": "2026-12-09T00:00:00Z",
                },
            )
            body = append_zsm_note("Base body", Path(tmp))
            self.assertIn("Base body", body)
            self.assertIn("ZSM: 234 zones from the STAC KML", body)
            self.assertIn("edition 2026-11", body)

    def test_failed_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {"status": "failed", "error": "connection refused"},
            )
            body = append_zsm_note("Base body", Path(tmp))
            self.assertIn("ZSM: source unavailable (connection refused)", body)

    def test_skipped_and_missing_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp, {"status": "skipped"})
            self.assertEqual(append_zsm_note("Base body", Path(tmp)), "Base body")
            self.assertEqual(
                append_zsm_note("Base body", Path(tmp) / "missing"),
                "Base body",
            )

    def test_invalid_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "zsm-summary.json").write_text("{not json", encoding="utf-8")
            self.assertEqual(append_zsm_note("Base body", Path(tmp)), "Base body")

    def test_non_dict_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp, ["not", "a", "dict"])
            self.assertEqual(append_zsm_note("Base body", Path(tmp)), "Base body")

    def test_empty_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {"status": "ok", "count": 1, "generated_at": "now"},
            )
            body = append_zsm_note(None, Path(tmp))
            self.assertTrue(body.startswith("ZSM:"))

    def test_local_source_does_not_claim_stac(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {
                    "status": "ok",
                    "source": "file",
                    "kml_url": "C:/fixtures/sample.kml",
                    "count": 2,
                    "generated_at": "now",
                },
            )
            body = append_zsm_note("Base body", Path(tmp))
            self.assertNotIn("STAC KML", body)
            self.assertIn("C:/fixtures/sample.kml", body)

    def test_missing_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp, {"status": "ok", "generated_at": "now"})
            body = append_zsm_note("Base body", Path(tmp))
            self.assertIn("ZSM: unknown zones", body)

    def test_skipped_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {
                    "status": "ok",
                    "count": 2,
                    "skipped": [
                        {"id": "1", "reason": "inactive", "kind": "inactive"}
                    ],
                    "generated_at": "now",
                },
            )
            body = append_zsm_note("Base body", Path(tmp))
            self.assertIn("1 inactive zone(s) skipped", body)


class ZsmOutputCheckTest(unittest.TestCase):
    def _write_summary(self, directory, summary):
        path = Path(directory) / "zsm-summary.json"
        path.write_text(json.dumps(summary), encoding="utf-8")

    def _write_asset(self, output_dir, name, text):
        poaff = Path(output_dir) / "_POAFF"
        poaff.mkdir(parents=True, exist_ok=True)
        (poaff / name).write_text(text, encoding="utf-8")

    def _write_assets(self, output_dir, text):
        self._write_asset(output_dir, "global@airspaces-vfr.geojson", text)
        self._write_asset(output_dir, "global@airspaces-freeflight.geojson", text)

    def test_not_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(zsm_output_error(Path(tmp), required=False))

    def test_missing_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn(
                "zsm-summary.json is missing",
                zsm_output_error(Path(tmp), required=True),
            )

    def test_ok_and_count_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {"status": "ok", "count": 2},
            )
            self._write_assets(tmp, "LFZSMDSTAC2996 LFZSMDSTAC5991")
            self.assertIsNone(zsm_output_error(Path(tmp), required=True))

    def test_ok_after_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {"status": "ok", "count": 2},
            )
            self._write_assets(tmp, "LFZSMDSTAC2996 LFZSMDSTAC5991")
            rename_output_files(Path(tmp), "aip-13-26")
            self.assertIsNone(zsm_output_error(Path(tmp), required=True))
            self.assertTrue(
                (Path(tmp) / "_POAFF" / "aip-13-26@airspaces-vfr.geojson").exists()
            )

    def test_count_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {"status": "ok", "count": 2},
            )
            self._write_assets(tmp, "LFZSMDSTAC2996")
            self.assertIn(
                "expected at least 2",
                zsm_output_error(Path(tmp), required=True),
            )

    def test_freeflight_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {"status": "ok", "count": 2},
            )
            self._write_asset(
                tmp,
                "global@airspaces-vfr.geojson",
                "LFZSMDSTAC2996 LFZSMDSTAC5991",
            )
            self.assertIn(
                "free-flight output",
                zsm_output_error(Path(tmp), required=True),
            )

    def test_invalid_skip_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {
                    "status": "ok",
                    "count": 2,
                    "skipped": [{"id": "3", "kind": "invalid"}],
                },
            )
            self._write_assets(tmp, "LFZSMDSTAC2996 LFZSMDSTAC5991")
            self.assertIn(
                "rejected 1 invalid zone",
                zsm_output_error(Path(tmp), required=True),
            )

    def test_inactive_skip_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {
                    "status": "ok",
                    "count": 2,
                    "skipped": [{"id": "3", "kind": "inactive"}],
                },
            )
            self._write_assets(tmp, "LFZSMDSTAC2996 LFZSMDSTAC5991")
            self.assertIsNone(zsm_output_error(Path(tmp), required=True))

    def test_zero_count_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp, {"status": "ok", "count": 0})
            self.assertIn(
                "no valid count",
                zsm_output_error(Path(tmp), required=True),
            )

    def test_failed_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp, {"status": "failed", "error": "boom"})
            self.assertIn(
                "status is 'failed'",
                zsm_output_error(Path(tmp), required=True),
            )

    def test_required_env_truthy_set(self):
        with patch.dict(os.environ, {"POAFF_ZSM_REQUIRED": "true"}):
            self.assertTrue(zsm_required_from_env())
        with patch.dict(os.environ, {"POAFF_ZSM_REQUIRED": "2"}):
            self.assertFalse(zsm_required_from_env())


class CollectReleaseFilesTest(unittest.TestCase):
    def test_requires_poaff_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            per_source = Path(tmp) / "ZSM"
            per_source.mkdir()
            (per_source / "ZSM@airspaces-all.geojson").write_text(
                "{}", encoding="utf-8"
            )
            self.assertEqual(collect_release_files(Path(tmp)), [])

    def test_reads_only_poaff_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            poaff = Path(tmp) / "_POAFF"
            poaff.mkdir()
            vfr = poaff / "global@airspaces-vfr.geojson"
            vfr.write_text("{}", encoding="utf-8")
            (poaff / "zsm-summary.json").write_text("{}", encoding="utf-8")
            self.assertEqual(collect_release_files(Path(tmp)), [vfr])


if __name__ == "__main__":
    unittest.main()
