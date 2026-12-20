"""Write STAC ZSM zones as an AIXM 4.5 snapshot.

The POAFF ``aixmReader`` accepts the same ZSM subset that the old BPa/STAC
files used: ``codeType=ZSM``, ``codeActivity=BIRD``, a 300 m AGL ceiling,
``TIMSH`` activation, and ``Avx`` polygon points.
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional
import xml.etree.ElementTree as ET

from .stac_kml import StacZone

XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
AIXM_SCHEMA = "../_aixm_xsd-4.5b/AIXM-Snapshot.xsd"
ACTIVATION_DESC = (
    "Survol interdit à moins de 300m/sol; "
    "période: 1=(01/01->31/08) 2=(01/11->31/12)"
)

ET.register_namespace("xsi", XSI_NS)


def _add_text(parent: ET.Element, tag: str, text: object) -> ET.Element:
    element = ET.SubElement(parent, tag)
    element.text = str(text)
    return element


# Integer DMS seconds match the legacy BPa/STAC AIXM files. The worst-case
# rounding shift is below ~15 m, negligible for a 300 m safety buffer.
def _dd_to_lat(value: float) -> str:
    hemisphere = "N" if value >= 0 else "S"
    value = abs(value)
    degrees = int(value)
    minutes = int((value - degrees) * 60)
    seconds = int(round(((value - degrees) * 60 - minutes) * 60))
    if seconds == 60:
        seconds = 0
        minutes += 1
    if minutes == 60:
        minutes = 0
        degrees += 1
    return "{0:02d}{1:02d}{2:02d}{3}".format(degrees, minutes, seconds, hemisphere)


def _dd_to_lon(value: float) -> str:
    hemisphere = "E" if value >= 0 else "W"
    value = abs(value)
    degrees = int(value)
    minutes = int((value - degrees) * 60)
    seconds = int(round(((value - degrees) * 60 - minutes) * 60))
    if seconds == 60:
        seconds = 0
        minutes += 1
    if minutes == 60:
        minutes = 0
        degrees += 1
    return "{0:03d}{1:02d}{2:02d}{3}".format(degrees, minutes, seconds, hemisphere)


def _timsh(parent: ET.Element, start: str, end: str) -> None:
    timsh = ET.SubElement(parent, "Timsh")
    # The old POAFF STAC output used UTC (the raw BPa test files used UTCW);
    # both all-day seasons are equivalent for the reader.
    _add_text(timsh, "codeTimeRef", "UTC")
    _add_text(timsh, "dateValidWef", start)
    _add_text(timsh, "dateValidTil", end)
    _add_text(timsh, "codeDay", "ANY")
    _add_text(timsh, "codeDayTil", "ANY")
    _add_text(timsh, "timeWef", "00:00")
    _add_text(timsh, "timeTil", "23:59")


def _remark(zone: StacZone, source: str, edition: Optional[str]) -> str:
    prefix = "[STAC/DGAC {0}]".format(edition) if edition else "[STAC/DGAC]"
    parts = [prefix]
    if zone.code:
        parts.append(zone.code)
    if source:
        parts.append("[source - {0}]".format(source))
    return " ".join(parts)


def _add_zone(root: ET.Element, zone: StacZone, source: str, edition: Optional[str]) -> None:
    code_id = "LFZSMDSTAC{0}".format(zone.stac_id)

    ase = ET.SubElement(root, "Ase")
    ase_uid = ET.SubElement(ase, "AseUid")
    ase_uid.set("mid", code_id)
    _add_text(ase_uid, "codeType", "ZSM")
    _add_text(ase_uid, "codeId", code_id)

    # No "(BIRD)" here: the reader appends the activity to the verbose name.
    _add_text(
        ase,
        "txtName",
        "PROTECT {0} {1} - Zone Tampon 300m/sol".format(zone.stac_id, zone.species),
    )
    _add_text(ase, "codeActivity", "BIRD")
    _add_text(ase, "codeDistVerUpper", "HEI")
    _add_text(ase, "valDistVerUpper", "985")
    _add_text(ase, "uomDistVerUpper", "FT")
    _add_text(ase, "codeDistVerLower", "HEI")
    _add_text(ase, "valDistVerLower", "0")
    _add_text(ase, "uomDistVerLower", "FT")

    att = ET.SubElement(ase, "Att")
    _add_text(att, "codeWorkHr", "TIMSH")
    _timsh(att, "01-01", "31-08")
    _timsh(att, "01-11", "31-12")
    _add_text(att, "txtRmkWorkHr", ACTIVATION_DESC)
    _add_text(ase, "txtRmk", _remark(zone, source, edition))

    abd = ET.SubElement(root, "Abd")
    abd_uid = ET.SubElement(abd, "AbdUid")
    abd_uid.set("mid", code_id)
    abd_ase_uid = ET.SubElement(abd_uid, "AseUid")
    abd_ase_uid.set("mid", code_id)
    _add_text(abd_ase_uid, "codeType", "ZSM")
    _add_text(abd_ase_uid, "codeId", code_id)

    for lon, lat in zone.points:
        avx = ET.SubElement(abd, "Avx")
        _add_text(avx, "codeType", "GRC")
        _add_text(avx, "geoLat", _dd_to_lat(lat))
        _add_text(avx, "geoLong", _dd_to_lon(lon))
        _add_text(avx, "codeDatum", "WGE")


def _indent(element: ET.Element, level: int = 0) -> None:
    indentation = "\n" + level * "  "
    if len(element):
        if not element.text or not element.text.strip():
            element.text = indentation + "  "
        last = None
        for last in element:
            _indent(last, level + 1)
        if not last.tail or not last.tail.strip():
            last.tail = indentation
    if level and (not element.tail or not element.tail.strip()):
        element.tail = indentation


def build_aixm(
    zones: Iterable[StacZone],
    source: str = "",
    edition: Optional[str] = None,
    created: Optional[str] = None,
) -> bytes:
    """Return an AIXM 4.5 snapshot for *zones* as UTF-8 bytes."""
    zones = tuple(zones)
    if not zones:
        raise ValueError("No ZSM zones to write")

    created = created or datetime.now(timezone.utc).replace(
        microsecond=0
    ).isoformat().replace("+00:00", "Z")

    root = ET.Element("AIXM-Snapshot")
    root.set(
        "{{{0}}}noNamespaceSchemaLocation".format(XSI_NS),
        AIXM_SCHEMA,
    )
    root.set("origin", "STAC-ZSM")
    root.set("version", "4.5")
    root.set("created", created)
    root.set("effective", created)

    for zone in zones:
        _add_zone(root, zone, source, edition)

    _indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def write_aixm(
    path: Path,
    zones: Iterable[StacZone],
    source: str = "",
    edition: Optional[str] = None,
    created: Optional[str] = None,
) -> None:
    """Write the AIXM snapshot to *path*, creating parent directories."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        build_aixm(zones, source=source, edition=edition, created=created)
    )
