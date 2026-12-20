#!/usr/bin/env python3
"""
Docker entrypoint script for POAFF SIA processing.
Handles input file preparation, encoding conversion, and dynamic configuration.
"""

import os
import sys
import shutil
import zipfile
import re
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent
APP_SRC = APP_ROOT / "poaff_bpa" / "src"
if str(APP_SRC) not in sys.path:
    sys.path.insert(0, str(APP_SRC))

from zsm.entrypoint import has_invalid_skips, prepare_zsm_inputs  # noqa: E402


def main():
    # Define paths
    temp_input = Path(os.environ.get("POAFF_INPUT_DIR", "/tmp/input"))
    sia_input = Path("/app/poaff_bpa/input/SIA")
    sia_src = sia_input / "src"

    # Validate input
    if not temp_input.exists():
        print("ERROR: /tmp/input directory not found. Mount input volume to /tmp/input")
        sys.exit(1)

    zip_files = list(temp_input.glob("*.zip"))
    if not zip_files:
        print("ERROR: No zip file found in /tmp/input")
        sys.exit(1)

    if len(zip_files) > 1:
        print("ERROR: Multiple zip files found. Only one zip file allowed.")
        sys.exit(1)

    zip_file = zip_files[0]
    print(f"Processing zip file: {zip_file.name}")

    # Create SIA directories
    sia_input.mkdir(parents=True, exist_ok=True)
    sia_src.mkdir(parents=True, exist_ok=True)

    # Copy and extract zip
    shutil.copy2(zip_file, sia_input)
    with zipfile.ZipFile(sia_input / zip_file.name, 'r') as zf:
        zf.extractall(sia_src)
    print(f"Extracted {zip_file.name} to {sia_src}")

    # List extracted files
    print("Files in src directory:")
    for file in sia_src.rglob("*"):
        if file.is_file():
            print(f"  {file.relative_to(sia_src)}")

    # List files in sia_input directory
    print("Files in SIA input directory:")
    for file in sia_input.iterdir():
        if file.is_file():
            print(f"  {file.name}")

    # Detect filenames using regex.
    # Support both naming conventions used by the SIA:
    #   New format: XML_SIA_YYYY-MM-DD.xml / AIXM4.5_all_FR_OM_YYYY-MM-DD.xml
    #   Old format: YYYYMMDD-YYYYMMDD_AIRAC-XXXX_xml_SIA-FR.xml /
    #               YYYYMMDD-YYYYMMDD_AIRAC-XXXX_aixm4.5_SIA-FR.xml
    xml_patterns = [
        re.compile(r'XML_SIA_(\d{4}-\d{2}-\d{2})\.xml'),
        re.compile(r'\d{8}-\d{8}_AIRAC-\d{4}_xml_SIA-FR(?:_BPa)?\.xml'),  # _BPa = Pascal Bazile suffix
    ]
    aixm_patterns = [
        re.compile(r'AIXM4\.5_all_FR_OM_(\d{4}-\d{2}-\d{2})\.xml'),
        re.compile(r'\d{8}-\d{8}_AIRAC-\d{4}_aixm4\.5_SIA-FR\.xml'),
    ]

    def _matches_any(name: str, patterns) -> bool:
        return any(p.fullmatch(name) for p in patterns)

    xml_file = None
    aixm_file = None

    print("Scanning for SIA files with expected naming pattern...")
    for file in sorted(sia_src.rglob("*")):
        if file.is_file():
            relative_path = file.relative_to(sia_src)
            print(f"  Checking file: {relative_path}")
            if xml_file is None and _matches_any(file.name, xml_patterns):
                xml_file = file
                print(f"    -> Found XML file: {relative_path}")
            elif aixm_file is None and _matches_any(file.name, aixm_patterns):
                aixm_file = file
                print(f"    -> Found AIXM file: {relative_path}")
            else:
                print(f"    -> No match for pattern")

    if xml_file is None and aixm_file is None:
        print("ERROR: No valid SIA files found with expected naming pattern")
        print("Expected patterns (new format):")
        print("  XML:  XML_SIA_YYYY-MM-DD.xml")
        print("  AIXM: AIXM4.5_all_FR_OM_YYYY-MM-DD.xml")
        print("Expected patterns (old format):")
        print("  XML:  YYYYMMDD-YYYYMMDD_AIRAC-XXXX_xml_SIA-FR.xml")
        print("  AIXM: YYYYMMDD-YYYYMMDD_AIRAC-XXXX_aixm4.5_SIA-FR.xml")
        sys.exit(1)

    if xml_file is not None:
        print(f"Converting encoding for {xml_file.relative_to(sia_src)}")

        # Read with ISO-8859-1, convert to UTF-8
        with open(xml_file, 'r', encoding='iso-8859-1') as f:
            content = f.read()

        # Update XML declaration
        content = content.replace('encoding="ISO-8859-1"', 'encoding="UTF-8"')

        # Write back as UTF-8
        with open(xml_file, 'w', encoding='utf-8') as f:
            f.write(content)

        print(f"Converted {xml_file.relative_to(sia_src)} to UTF-8")
    else:
        print("WARNING: No XML file found for encoding conversion")

    # Prepare the optional ZSM source (official STAC KML) before running POAFF.
    zsm_aixm, zsm_summary = prepare_zsm_inputs(
        input_dir=APP_ROOT / "poaff_bpa" / "input" / "ZSMs",
        output_dir=APP_ROOT / "poaff_bpa" / "output",
        environ=os.environ,
    )
    if zsm_summary.get("status") == "ok":
        print(
            "ZSM: {0} zones from {1} (edition {2})".format(
                zsm_summary.get("count"),
                zsm_summary.get("kml_url"),
                zsm_summary.get("edition") or "unknown",
            )
        )
        skipped = zsm_summary.get("skipped") or []
        if skipped:
            details = "; ".join(
                "{0}: {1}".format(item.get("id") or "?", item.get("reason"))
                for item in skipped[:3]
            )
            print(
                "WARNING: ZSM skipped {0} invalid/inactive zone(s): {1}".format(
                    len(skipped), details
                )
            )
        if has_invalid_skips(zsm_summary) and zsm_summary.get("required"):
            print("ERROR: ZSM KML has invalid zones and ZSM is required")
            sys.exit(1)
    elif zsm_summary.get("status") == "failed":
        print("WARNING: ZSM import failed: {0}".format(zsm_summary.get("error")))
        if zsm_summary.get("required"):
            print("ERROR: ZSM is required for this run")
            sys.exit(1)
    else:
        print("ZSM: skipped")

    # Build command line arguments for poaff.py
    cmd_args = ["python", "poaff.py"]
    
    if xml_file is not None:
        xml_path = f"../input/SIA/src/{xml_file.relative_to(sia_src).as_posix()}"
        cmd_args.extend(["--sia-xml", xml_path])
        print(f"Will pass --sia-xml {xml_path}")
    
    if aixm_file is not None:
        aixm_path = f"../input/SIA/src/{aixm_file.relative_to(sia_src).as_posix()}"
        cmd_args.extend(["--sia-aixm", aixm_path])
        print(f"Will pass --sia-aixm {aixm_path}")

    if zsm_aixm is not None:
        cmd_args.extend(["--zsm-aixm", zsm_aixm])
        print(f"Will pass --zsm-aixm {zsm_aixm}")

    # Change to correct working directory and run poaff.py
    os.chdir("/app/poaff_bpa/src")
    print(f"Running: {' '.join(cmd_args)}")
    os.execvp("python", cmd_args)

if __name__ == "__main__":
    main()