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
    read_zsm_ids,
    zsm_output_error,
    zsm_required_from_env,
)

ZSM_IDS = ["LFZSMDSTAC2996", "LFZSMDSTAC5991"]

GEOJSON_BASES = (
    "airspaces-vfr.geojson",
    "airspaces-freeflight.geojson",
)
OPENAIR_BASES = (
    "airspaces-vfr-gpsWithTopo.txt",
    "airspaces-vfr-gpsWithoutTopo.txt",
    "airspaces-freeflight-gpsWithTopo.txt",
)


def _aip_feature(zone_id):
    return {
        "type": "Feature",
        "properties": {
            "id": zone_id,
            "GUId": zone_id,
            "class": "D",
            "nameV": "AIP {0}".format(zone_id),
        },
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[0, 0], [0, 1], [1, 1], [0, 0]]],
        },
    }


def _zsm_feature(zone_id):
    return {
        "type": "Feature",
        "properties": {
            "id": zone_id,
            "GUId": zone_id,
            "class": "ZSM",
            "nameV": "PROTECT {0}".format(zone_id),
        },
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[2, 2], [2, 3], [3, 3], [2, 2]]],
        },
    }


def _geojson(features):
    return json.dumps(
        {
            "type": "FeatureCollection",
            "headerFile": {"numberOfAreas": len(features)},
            "features": features,
        }
    )


def _aip_openair_block(zone_id):
    return (
        "AC D\n"
        "AN AIP {0}\n"
        "*AUID GUId={0} UId={0} Id={0}\n"
        "AH 5000FT\n"
        "AL SFC\n"
        "V X=0:0:00 N 000:00:00 E\n"
        "DC 1.0"
    ).format(zone_id)


def _zsm_openair_block(zone_id):
    return (
        "AC ZSM\n"
        "AY PROTECT\n"
        "AN PROTECT {0}\n"
        "*AUID GUId={0} UId={0} Id={0}\n"
        "AH 985FT\n"
        "AL SFC\n"
        "V X=2:0:00 N 002:0:00 E\n"
        "DC 1.0"
    ).format(zone_id)


def _openair(blocks):
    header = "{0}\n* header\n{0}\n\n".format("*" * 50)
    return header + "\n\n".join(blocks) + "\n"


class LayoutAssetMixin:
    def _write_summary(self, directory, summary=None):
        if summary is None:
            summary = {
                "status": "ok",
                "count": len(ZSM_IDS),
                "ids": list(ZSM_IDS),
            }
        path = Path(directory) / "zsm-summary.json"
        path.write_text(json.dumps(summary), encoding="utf-8")

    def _write_asset(self, output_dir, name, text):
        poaff = Path(output_dir) / "_POAFF"
        poaff.mkdir(parents=True, exist_ok=True)
        (poaff / name).write_text(text, encoding="utf-8")

    def _write_layout_assets(self, output_dir, zsm_ids=None):
        if zsm_ids is None:
            zsm_ids = ZSM_IDS
        for base in GEOJSON_BASES:
            aip_id = "LFLL10" if "vfr" in base else "LFLL20"
            aip_feature = _aip_feature(aip_id)
            zsm_features = [_zsm_feature(zone_id) for zone_id in zsm_ids]
            stem = base[: -len(".geojson")]
            self._write_asset(
                output_dir,
                "global@{0}.geojson".format(stem),
                _geojson([aip_feature] + zsm_features),
            )
            self._write_asset(
                output_dir,
                "global@{0}-aip.geojson".format(stem),
                _geojson([aip_feature]),
            )
            self._write_asset(
                output_dir,
                "global@{0}-zsm.geojson".format(stem),
                _geojson(zsm_features),
            )
        for base in OPENAIR_BASES:
            aip_id = "LFLL10" if "vfr" in base else "LFLL20"
            aip_block = _aip_openair_block(aip_id)
            zsm_blocks = [_zsm_openair_block(zone_id) for zone_id in zsm_ids]
            stem = base[: -len(".txt")]
            self._write_asset(
                output_dir,
                "global@{0}.txt".format(stem),
                _openair([aip_block] + zsm_blocks),
            )
            self._write_asset(
                output_dir,
                "global@{0}-aip.txt".format(stem),
                _openair([aip_block]),
            )
            self._write_asset(
                output_dir,
                "global@{0}-zsm.txt".format(stem),
                _openair(zsm_blocks),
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
                    "ids": ["LFZSMDSTAC1"],
                    "edition": "2026-11",
                    "generated_at": "2026-12-09T00:00:00Z",
                },
            )
            body = append_zsm_note("Base body", Path(tmp))
            self.assertIn("Base body", body)
            self.assertIn("ZSM: 234 zones from the STAC KML", body)
            self.assertIn("edition 2026-11", body)
            self.assertIn("AIP + ZSM", body)
            self.assertIn("-aip", body)
            self.assertIn("-zsm", body)

    def test_failed_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {"status": "failed", "error": "connection refused"},
            )
            body = append_zsm_note("Base body", Path(tmp))
            self.assertIn("ZSM: source unavailable (connection refused)", body)
            self.assertIn("AIP only", body)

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


class ZsmOutputCheckTest(LayoutAssetMixin, unittest.TestCase):
    def test_not_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(zsm_output_error(Path(tmp), required=False))

    def test_missing_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("zsm-summary.json is missing", error)
            self.assertNotIn("unreadable", error)

    def test_invalid_json_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "zsm-summary.json").write_text(
                "{not json", encoding="utf-8"
            )
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("zsm-summary.json is unreadable or invalid JSON", error)
            self.assertNotIn("is missing", error)

    def test_non_dict_summary_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp, ["not", "a", "dict"])
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("zsm-summary.json is invalid (not a JSON object)", error)
            self.assertNotIn("is missing", error)

    def test_ok_layout_before_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            self.assertIsNone(zsm_output_error(Path(tmp), required=True))

    def test_ok_layout_after_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            rename_output_files(Path(tmp), "aip-13-26")
            self.assertIsNone(zsm_output_error(Path(tmp), required=True))
            poaff = Path(tmp) / "_POAFF"
            for name in (
                "aip-13-26@airspaces-vfr.geojson",
                "aip-13-26@airspaces-vfr-aip.geojson",
                "aip-13-26@airspaces-vfr-zsm.geojson",
                "aip-13-26@airspaces-freeflight-aip.geojson",
                "aip-13-26@airspaces-vfr-gpsWithTopo-aip.txt",
                "aip-13-26@airspaces-freeflight-gpsWithTopo-zsm.txt",
            ):
                self.assertTrue((poaff / name).exists(), name)

    def test_summary_missing_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp, {"status": "ok", "count": 2})
            self._write_layout_assets(tmp)
            self.assertIn(
                "no valid ids",
                zsm_output_error(Path(tmp), required=True),
            )

    def test_summary_ids_disagree_with_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {"status": "ok", "count": 3, "ids": list(ZSM_IDS)},
            )
            self._write_layout_assets(tmp, list(ZSM_IDS) + ["LFZSMDSTAC100"])
            self.assertIn(
                "lists 2 ids for 3 zones",
                zsm_output_error(Path(tmp), required=True),
            )

    def test_summary_duplicate_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {"status": "ok", "count": 2, "ids": [ZSM_IDS[0], ZSM_IDS[0]]},
            )
            self._write_layout_assets(tmp)
            self.assertIn(
                "duplicated",
                zsm_output_error(Path(tmp), required=True),
            )

    def test_summary_invalid_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {"status": "ok", "count": 2, "ids": [ZSM_IDS[0], "not-an-id"]},
            )
            self._write_layout_assets(tmp)
            self.assertIn(
                "invalid id",
                zsm_output_error(Path(tmp), required=True),
            )

    def test_count_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp, [ZSM_IDS[0]])
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("expected 2", error)

    def test_combined_extra_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            self._write_asset(
                tmp,
                "global@airspaces-vfr.geojson",
                _geojson(
                    [
                        _aip_feature("LFLL10"),
                        _zsm_feature(ZSM_IDS[0]),
                        _zsm_feature(ZSM_IDS[1]),
                        _zsm_feature("LFZSMDSTAC9999"),
                    ]
                ),
            )
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("combined VFR GeoJSON", error)
            self.assertIn("unexpected 1", error)

    def test_freeflight_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            (Path(tmp) / "_POAFF" / "global@airspaces-freeflight.geojson").unlink()
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("free-flight GeoJSON", error)
            self.assertIn("missing", error)

    def test_aip_missing_sibling(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            (Path(tmp) / "_POAFF" / "global@airspaces-vfr-aip.geojson").unlink()
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("AIP-only VFR GeoJSON", error)
            self.assertIn("missing", error)

    def test_zsm_missing_openair_sibling(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            (
                Path(tmp)
                / "_POAFF"
                / "global@airspaces-freeflight-gpsWithTopo-zsm.txt"
            ).unlink()
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("ZSM-only free-flight OpenAir gpsWithTopo", error)

    def test_aip_contains_zsm_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            combined = (
                Path(tmp) / "_POAFF" / "global@airspaces-vfr.geojson"
            ).read_text(encoding="utf-8")
            self._write_asset(tmp, "global@airspaces-vfr-aip.geojson", combined)
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("AIP-only VFR GeoJSON", error)
            self.assertIn("expected none", error)

    def test_zsm_only_id_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            self._write_asset(
                tmp,
                "global@airspaces-freeflight-zsm.geojson",
                _geojson([_zsm_feature(ZSM_IDS[0])]),
            )
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("ZSM-only free-flight GeoJSON", error)
            self.assertIn("expected 2", error)

    def test_aip_not_equal_combined_without_zsm(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            self._write_asset(
                tmp,
                "global@airspaces-vfr-aip.geojson",
                _geojson([_aip_feature("LFLL99")]),
            )
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("AIP-only VFR GeoJSON", error)
            self.assertIn("does not equal the combined output without ZSM rows", error)

    def test_zsm_not_equal_combined_zsm_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            changed = _zsm_feature(ZSM_IDS[0])
            changed["properties"]["nameV"] = "changed"
            self._write_asset(
                tmp,
                "global@airspaces-freeflight-zsm.geojson",
                _geojson([changed, _zsm_feature(ZSM_IDS[1])]),
            )
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("ZSM-only free-flight GeoJSON", error)
            self.assertIn("does not equal the combined ZSM rows", error)

    def test_openair_aip_not_equal(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            self._write_asset(
                tmp,
                "global@airspaces-vfr-gpsWithTopo-aip.txt",
                _openair([_aip_openair_block("LFLL99")]),
            )
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("AIP-only VFR OpenAir gpsWithTopo", error)
            self.assertIn("does not equal the combined output without ZSM rows", error)

    def test_openair_zsm_not_equal(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            changed = _zsm_openair_block(ZSM_IDS[1]).replace(
                "AH 985FT", "AH 999FT"
            )
            self._write_asset(
                tmp,
                "global@airspaces-vfr-gpsWithoutTopo-zsm.txt",
                _openair([_zsm_openair_block(ZSM_IDS[0]), changed]),
            )
            error = zsm_output_error(Path(tmp), required=True)
            self.assertIn("ZSM-only VFR OpenAir gpsWithoutTopo", error)
            self.assertIn("does not equal the combined ZSM rows", error)

    def test_warning_variant_not_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp)
            self._write_layout_assets(tmp)
            warning = (
                Path(tmp)
                / "_POAFF"
                / "global@airspaces-freeflight-warning.geojson"
            )
            warning.write_text(_geojson([_aip_feature("LFD1Q")]), encoding="utf-8")
            self.assertIsNone(zsm_output_error(Path(tmp), required=True))

    def test_invalid_skip_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(
                tmp,
                {
                    "status": "ok",
                    "count": 2,
                    "ids": list(ZSM_IDS),
                    "skipped": [{"id": "3", "kind": "invalid"}],
                },
            )
            self._write_layout_assets(tmp)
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
                    "ids": list(ZSM_IDS),
                    "skipped": [{"id": "3", "kind": "inactive"}],
                },
            )
            self._write_layout_assets(tmp)
            self.assertIsNone(zsm_output_error(Path(tmp), required=True))

    def test_zero_count_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_summary(tmp, {"status": "ok", "count": 0, "ids": []})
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


class CollectReleaseFilesTest(LayoutAssetMixin, unittest.TestCase):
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

    def test_collects_and_renames_layout_siblings(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_layout_assets(tmp)
            self._write_summary(tmp)
            names = {p.name for p in collect_release_files(Path(tmp))}
            self.assertIn("global@airspaces-vfr.geojson", names)
            self.assertIn("global@airspaces-vfr-aip.geojson", names)
            self.assertIn("global@airspaces-vfr-zsm.geojson", names)
            self.assertIn("global@airspaces-freeflight-zsm.geojson", names)
            self.assertIn("global@airspaces-vfr-gpsWithTopo-aip.txt", names)
            self.assertIn("global@airspaces-freeflight-gpsWithTopo-zsm.txt", names)
            self.assertNotIn("zsm-summary.json", names)
            self.assertEqual(len(names), 15)

            rename_output_files(Path(tmp), "aip-13-26")
            renamed = {p.name for p in collect_release_files(Path(tmp))}
            self.assertEqual(len(renamed), 15)
            self.assertIn("aip-13-26@airspaces-vfr.geojson", renamed)
            self.assertIn("aip-13-26@airspaces-vfr-aip.geojson", renamed)
            self.assertIn("aip-13-26@airspaces-vfr-zsm.geojson", renamed)
            self.assertIn("aip-13-26@airspaces-freeflight-aip.geojson", renamed)
            self.assertIn("aip-13-26@airspaces-vfr-gpsWithoutTopo-zsm.txt", renamed)

    def test_read_zsm_ids_is_prefix_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_layout_assets(tmp)
            rename_output_files(Path(tmp), "aip-13-26")
            self.assertEqual(
                read_zsm_ids(Path(tmp), "*@airspaces-vfr.geojson"),
                set(ZSM_IDS),
            )
            self.assertEqual(
                read_zsm_ids(Path(tmp), "*@airspaces-vfr-aip.geojson"),
                set(),
            )


if __name__ == "__main__":
    unittest.main()
