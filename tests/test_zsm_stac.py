import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "poaff_bpa" / "src"))

from zsm.aixm import build_aixm  # noqa: E402
from zsm.prepare import prepare_zsm, write_summary  # noqa: E402
from zsm.stac_kml import (  # noqa: E402
    extract_edition,
    find_kml_url,
    parse_kml,
    parse_kml_report,
)

FIXTURE = Path(__file__).parent / "fixtures" / "stac_zsm_sample.kml"
PAGE_FIXTURE = Path(__file__).parent / "fixtures" / "stac_zsm_page.html"


def elements(root, name):
    return [element for element in root.iter() if element.tag.rsplit("}", 1)[-1] == name]


def placemark_fragment(simple_data, geometry):
    return (
        "<Placemark>"
        '<ExtendedData><SchemaData>{simple_data}</SchemaData></ExtendedData>'
        "{geometry}"
        "</Placemark>"
    ).format(simple_data=simple_data, geometry=geometry)


def xml_document(*fragments):
    return (
        '<?xml version="1.0"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        "{fragments}"
        "</Document></kml>"
    ).format(fragments="".join(fragments)).encode("utf-8")


def placemark(simple_data, geometry):
    return xml_document(placemark_fragment(simple_data, geometry))


POLYGON = (
    "<Polygon><outerBoundaryIs><LinearRing><coordinates>"
    "6.0,46.0 6.1,46.1 6.2,46.0 6.0,46.0"
    "</coordinates></LinearRing></outerBoundaryIs></Polygon>"
)
SIMPLE = (
    '<SimpleData name="id_zsm_tampon">1</SimpleData>'
    '<SimpleData name="actif">1</SimpleData>'
    '<SimpleData name="code_zsm">ZSM test</SimpleData>'
)


class StacKmlTest(unittest.TestCase):
    def test_parse_fixture(self):
        zones = parse_kml(FIXTURE.read_bytes())
        self.assertEqual(len(zones), 2)
        self.assertEqual(zones[0].stac_id, "2996")
        self.assertEqual(zones[0].species, "Gypaète barbu")
        self.assertEqual(len(zones[0].points), 5)
        self.assertIn("Chardonnières", zones[0].code)
        self.assertNotIn("\n", zones[0].code)
        self.assertEqual(zones[1].stac_id, "5991")

    def test_parse_report_is_clean_for_fixture(self):
        report = parse_kml_report(FIXTURE.read_bytes())
        self.assertEqual(len(report.zones), 2)
        self.assertEqual(report.skipped, ())

    def test_extract_edition(self):
        url = "https://example.test/zsm_tampon__kml__11__2026__gbeut.kml"
        self.assertEqual(extract_edition(url), "2026-11")
        self.assertIsNone(extract_edition("local.kml"))

    def test_find_kml_url_chooses_newest_and_handles_query(self):
        self.assertEqual(
            find_kml_url(
                PAGE_FIXTURE.read_text(encoding="utf-8"),
                "https://www.stac.aviation-civile.gouv.fr/fr/zsm",
            ),
            "https://www.stac.aviation-civile.gouv.fr/sites/default/files/"
            "zsm_tampon__kml__11__2026__new.kml?download=1",
        )

    def test_find_kml_url_rejects_unexpected_host(self):
        with self.assertRaises(ValueError):
            find_kml_url(
                '<a href="https://example.com/zsm_tampon__kml__11__2026__x.kml">x</a>',
                "https://www.stac.aviation-civile.gouv.fr/fr/zsm",
            )

    def test_find_kml_url_missing(self):
        with self.assertRaises(ValueError):
            find_kml_url("<html>no link</html>")

    def test_empty_kml(self):
        with self.assertRaises(ValueError):
            parse_kml(
                b'<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"/>'
            )

    def test_doctype_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_kml(b'<!DOCTYPE kml [<!ENTITY x "y">]><kml/>')

    def test_invalid_coordinate_is_reported(self):
        data = placemark(
            SIMPLE,
            "<Polygon><outerBoundaryIs><LinearRing><coordinates>"
            "6.0,46.0 6.1,46.1 bad 6.0,46.0"
            "</coordinates></LinearRing></outerBoundaryIs></Polygon>",
        )
        report = parse_kml_report(data)
        self.assertEqual(report.zones, ())
        self.assertEqual(len(report.skipped), 1)
        self.assertEqual(report.skipped[0].kind, "invalid")
        self.assertIn("invalid coordinate token", report.skipped[0].reason)

    def test_inactive_zone_is_reported(self):
        data = placemark(
            SIMPLE.replace('name="actif">1', 'name="actif">0'),
            POLYGON,
        )
        report = parse_kml_report(data)
        self.assertEqual(report.zones, ())
        self.assertEqual(report.skipped[0].kind, "inactive")
        self.assertIn("inactive zone", report.skipped[0].reason)

    def test_multi_geometry_is_reported(self):
        data = placemark(
            SIMPLE,
            "<MultiGeometry>{0}</MultiGeometry>".format(POLYGON),
        )
        report = parse_kml_report(data)
        self.assertEqual(report.zones, ())
        self.assertIn("MultiGeometry", report.skipped[0].reason)

    def test_inner_boundary_is_reported(self):
        data = placemark(
            SIMPLE,
            "<Polygon><outerBoundaryIs><LinearRing><coordinates>"
            "6.0,46.0 6.1,46.1 6.2,46.0 6.0,46.0"
            "</coordinates></LinearRing></outerBoundaryIs>"
            "<innerBoundaryIs><LinearRing><coordinates>"
            "6.0,46.0 6.01,46.01 6.0,46.0"
            "</coordinates></LinearRing></innerBoundaryIs></Polygon>",
        )
        report = parse_kml_report(data)
        self.assertEqual(report.zones, ())
        self.assertIn("inner boundaries", report.skipped[0].reason)

    def test_missing_id_is_reported(self):
        data = placemark(
            '<SimpleData name="actif">1</SimpleData>',
            POLYGON,
        )
        report = parse_kml_report(data)
        self.assertEqual(report.zones, ())
        self.assertIn("missing id_zsm_tampon", report.skipped[0].reason)

    def test_duplicate_id_is_reported(self):
        fragment = placemark_fragment(SIMPLE, POLYGON)
        report = parse_kml_report(xml_document(fragment, fragment))
        self.assertEqual(len(report.zones), 1)
        self.assertEqual(len(report.skipped), 1)
        self.assertEqual(report.skipped[0].kind, "invalid")
        self.assertIn("duplicate id_zsm_tampon", report.skipped[0].reason)


class AixmWriterTest(unittest.TestCase):
    def setUp(self):
        self.zones = parse_kml(FIXTURE.read_bytes())
        self.xml = build_aixm(
            self.zones,
            source="https://example.test/zsm_tampon__kml__11__2026__gbeut.kml",
            edition="2026-11",
            created="2026-12-09T00:00:00Z",
        )
        self.root = ET.fromstring(self.xml)

    def test_root(self):
        self.assertEqual(self.root.tag, "AIXM-Snapshot")
        self.assertEqual(self.root.get("version"), "4.5")
        self.assertEqual(self.root.get("origin"), "STAC-ZSM")
        self.assertEqual(self.root.get("created"), "2026-12-09T00:00:00Z")

    def test_ase_fields(self):
        ases = elements(self.root, "Ase")
        self.assertEqual(len(ases), 2)
        code_ids = [element.text for element in elements(self.root, "codeId")]
        self.assertIn("LFZSMDSTAC2996", code_ids)
        self.assertIn("LFZSMDSTAC5991", code_ids)
        self.assertEqual(
            [element.text for element in elements(self.root, "codeType")][0],
            "ZSM",
        )
        self.assertEqual(
            [element.text for element in elements(self.root, "codeActivity")][0],
            "BIRD",
        )

        names = [element.text for element in elements(self.root, "txtName")]
        self.assertTrue(all("(BIRD)" not in name for name in names))
        self.assertIn("Gypaète barbu", names[0])

    def test_activation(self):
        timsh = elements(self.root, "Timsh")
        self.assertEqual(len(timsh), 4)
        dates = [element.text for element in elements(self.root, "dateValidWef")]
        self.assertIn("01-01", dates)
        self.assertIn("01-11", dates)

    def test_borders(self):
        self.assertEqual(len(elements(self.root, "Avx")), 10)
        mids = [
            element.get("mid")
            for element in elements(self.root, "AseUid")
            if element.get("mid")
        ]
        self.assertIn("LFZSMDSTAC2996", mids)
        self.assertIn("LFZSMDSTAC5991", mids)

    def test_remark_mentions_source(self):
        remarks = [element.text for element in elements(self.root, "txtRmk")]
        self.assertTrue(any("[STAC/DGAC 2026-11]" in remark for remark in remarks))
        self.assertTrue(any("source - https://example.test" in remark for remark in remarks))


class PrepareTest(unittest.TestCase):
    def test_prepare_local_kml(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "zsm_aixm45.xml"
            summary = prepare_zsm(output, kml_source=str(FIXTURE))
            self.assertEqual(summary["status"], "ok")
            self.assertEqual(summary["count"], 2)
            self.assertEqual(summary["skipped"], [])
            self.assertEqual(summary["source"], "file")
            self.assertTrue(output.exists())
            ET.parse(str(output))

            summary_path = Path(tmp) / "zsm-summary.json"
            write_summary(summary_path, summary)
            stored = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertEqual(stored["count"], 2)


if __name__ == "__main__":
    unittest.main()
