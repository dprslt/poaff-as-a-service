import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "poaff_bpa" / "src"))

from poaffOutputs import (  # noqa: E402
    cstLayoutVariants,
    isAreaInVariant,
    applyVariantFileName,
)


class LayoutVariantsTest(unittest.TestCase):
    def test_variants(self):
        self.assertEqual(cstLayoutVariants, ("aip", "zsm"))

    def test_aip_excludes_zsm_source(self):
        self.assertTrue(isAreaInVariant({"keySrcFile": "SIA-AIXM"}, "aip"))
        self.assertTrue(isAreaInVariant({"keySrcFile": "AreasRef"}, "aip"))
        self.assertTrue(isAreaInVariant({}, "aip"))
        self.assertFalse(isAreaInVariant({"keySrcFile": "ZSM"}, "aip"))

    def test_zsm_only_keeps_zsm_source(self):
        self.assertTrue(isAreaInVariant({"keySrcFile": "ZSM"}, "zsm"))
        self.assertFalse(isAreaInVariant({"keySrcFile": "SIA-AIXM"}, "zsm"))
        self.assertFalse(isAreaInVariant({"keySrcFile": "AreasRef"}, "zsm"))
        self.assertFalse(isAreaInVariant({}, "zsm"))

    def test_combined_keeps_all(self):
        self.assertTrue(isAreaInVariant({"keySrcFile": "ZSM"}))
        self.assertTrue(isAreaInVariant({"keySrcFile": "SIA-AIXM"}))
        self.assertTrue(isAreaInVariant({"keySrcFile": "ZSM"}, None))

    def test_unknown_variant(self):
        with self.assertRaises(ValueError):
            isAreaInVariant({"keySrcFile": "ZSM"}, "other")

    def test_variant_file_names(self):
        cases = {
            "global@airspaces-vfr.geojson": (
                "global@airspaces-vfr-aip.geojson",
                "global@airspaces-vfr-zsm.geojson",
            ),
            "global@airspaces-freeflight.geojson": (
                "global@airspaces-freeflight-aip.geojson",
                "global@airspaces-freeflight-zsm.geojson",
            ),
            "global@airspaces-vfr-gpsWithTopo.txt": (
                "global@airspaces-vfr-gpsWithTopo-aip.txt",
                "global@airspaces-vfr-gpsWithTopo-zsm.txt",
            ),
            "global@airspaces-vfr-gpsWithoutTopo.txt": (
                "global@airspaces-vfr-gpsWithoutTopo-aip.txt",
                "global@airspaces-vfr-gpsWithoutTopo-zsm.txt",
            ),
            "global@airspaces-freeflight-gpsWithTopo.txt": (
                "global@airspaces-freeflight-gpsWithTopo-aip.txt",
                "global@airspaces-freeflight-gpsWithTopo-zsm.txt",
            ),
        }
        for name, (aip, zsm) in cases.items():
            self.assertEqual(applyVariantFileName(name, "aip"), aip)
            self.assertEqual(applyVariantFileName(name, "zsm"), zsm)
            self.assertEqual(applyVariantFileName(name), name)
            self.assertEqual(applyVariantFileName(name, None), name)


if __name__ == "__main__":
    unittest.main()
