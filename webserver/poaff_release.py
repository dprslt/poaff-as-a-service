"""
Release helpers shared by the web server (app.py) and the headless CLI
(publish_cli.py): AIRAC cycle from the SIA zip name, output renaming, and
GitHub release creation.
"""

import json
import os
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import requests

# Files whose names match this pattern are included in GitHub releases,
# mirroring the pattern from the aip-02-26 release assets.
RELEASE_FILENAME_RE = re.compile(r".+@airspaces-.+\.(txt|geojson)$")

# New SIA delivery zip format: export_xml_bd_sia_YYYY-MM-DD-vXX.zip
# where YYYY-MM-DD is the AIRAC effective date.
ZIP_FILENAME_RE = re.compile(
    r"export_xml_bd_sia_(\d{4})-(\d{2})-(\d{2})-v(\d{2})\.zip$"
)


# ---------------------------------------------------------------------------
# AIRAC helpers
# ---------------------------------------------------------------------------

def parse_airac_from_filename(filename: str) -> Optional[dict]:
    """Extract AIRAC cycle info from a SIA delivery zip filename.

    Expected filename format:
        export_xml_bd_sia_YYYY-MM-DD-vXX.zip

    Returns a dict with tag, name, body, dates, cycle number, etc., or None
    if the filename does not match.
    """
    m = ZIP_FILENAME_RE.match(filename)
    if not m:
        return None

    year, month, day, _version = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
    start_date = date(year, month, day)
    end_date = start_date + timedelta(days=27)

    # AIRAC cycles: 28-day cycles from epoch 1901-01-10
    epoch = date(1901, 1, 10)
    jan1 = date(year, 1, 1)
    days_since_epoch = (jan1 - epoch).days
    offset = days_since_epoch % 28
    first_of_year = jan1 if offset == 0 else jan1 + timedelta(days=28 - offset)
    delta_in_year = (start_date - first_of_year).days
    cycle = (delta_in_year // 28) + 1
    year_short = year % 100

    tag = f"aip-{cycle:02d}-{year_short:02d}"
    name = f"AIP {cycle:02d}/{year_short:02d}"
    body = (
        f"En vigueur du {start_date.strftime('%d/%m/%Y')} "
        f"au {end_date.strftime('%d/%m/%Y')} inclus"
    )

    # Mark as latest if this cycle has not yet fully ended
    is_latest = end_date >= date.today()

    return {
        "tag": tag,
        "name": name,
        "body": body,
        "start_date": start_date,
        "end_date": end_date,
        "cycle": cycle,
        "year_short": year_short,
        "is_latest": is_latest,
    }


# ---------------------------------------------------------------------------
# ZSM summary
# ---------------------------------------------------------------------------

ZSM_SUMMARY_FILE = "zsm-summary.json"

ZSM_ID_RE = re.compile(r"LFZSMDSTAC\d+")

# Layout A: main global assets come as combined (AIP + ZSM), AIP-only (-aip)
# and ZSM-only (-zsm). The leading '*' keeps the patterns prefix-independent
# ('global@' before rename_output_files, 'aip-MM-YY@' after).
ZSM_LAYOUT_ASSETS = (
    (
        "VFR GeoJSON",
        "*@airspaces-vfr.geojson",
        "*@airspaces-vfr-aip.geojson",
        "*@airspaces-vfr-zsm.geojson",
    ),
    (
        "free-flight GeoJSON",
        "*@airspaces-freeflight.geojson",
        "*@airspaces-freeflight-aip.geojson",
        "*@airspaces-freeflight-zsm.geojson",
    ),
    (
        "VFR OpenAir gpsWithTopo",
        "*@airspaces-vfr-gpsWithTopo.txt",
        "*@airspaces-vfr-gpsWithTopo-aip.txt",
        "*@airspaces-vfr-gpsWithTopo-zsm.txt",
    ),
    (
        "VFR OpenAir gpsWithoutTopo",
        "*@airspaces-vfr-gpsWithoutTopo.txt",
        "*@airspaces-vfr-gpsWithoutTopo-aip.txt",
        "*@airspaces-vfr-gpsWithoutTopo-zsm.txt",
    ),
    (
        "free-flight OpenAir gpsWithTopo",
        "*@airspaces-freeflight-gpsWithTopo.txt",
        "*@airspaces-freeflight-gpsWithTopo-aip.txt",
        "*@airspaces-freeflight-gpsWithTopo-zsm.txt",
    ),
)

ZSM_LAYOUT_FILE_NOTE = (
    "Main global files: the existing @airspaces-vfr and @airspaces-freeflight "
    "files (GeoJSON and OpenAir) are AIP + ZSM; the -aip siblings are AIP only; "
    "the -zsm siblings are ZSM only; regional geo* files stay AIP + ZSM."
)


def load_zsm_summary(output_dir: Path):
    """Read ``zsm-summary.json``, distinguishing absent from unreadable/invalid.

    Returns ``(summary, error)``: ``error`` is ``"missing"`` when the file does
    not exist, or a description when it cannot be read/parsed or is not a JSON
    object. Callers that need the guard fail-closed behaviour should use this
    instead of :func:`read_zsm_summary`.
    """
    path = Path(output_dir) / ZSM_SUMMARY_FILE
    if not path.exists():
        return None, "missing"
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "unreadable or invalid JSON"
    if not isinstance(summary, dict):
        return None, "invalid (not a JSON object)"
    return summary, None


def read_zsm_summary(output_dir: Path) -> Optional[dict]:
    """Read the entrypoint's ZSM report, or ``None`` when absent/invalid."""
    summary, error = load_zsm_summary(output_dir)
    return summary if error is None else None


def _asset_text(path: Path) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


def zsm_ids_in_text(text: str) -> set:
    """Return the distinct ``LFZSMDSTAC*`` ids found in *text*."""
    return set(ZSM_ID_RE.findall(text))


def read_zsm_ids(
    output_dir: Path, pattern: str = "*@airspaces-vfr.geojson"
) -> set:
    """Return the distinct ids in release files matching *pattern*."""
    poaff_dir = Path(output_dir) / "_POAFF"
    if not poaff_dir.exists():
        return set()
    ids = set()
    for path in poaff_dir.glob(pattern):
        if path.is_file():
            ids.update(zsm_ids_in_text(_asset_text(path)))
    return ids


def count_zsm_ids(
    output_dir: Path, pattern: str = "*@airspaces-vfr.geojson"
) -> int:
    """Count distinct ``LFZSMDSTAC*`` ids in release files matching *pattern*.

    The leading ``*`` makes this independent of the output prefix
    (``global@`` before ``rename_output_files``, ``aip-MM-YY@`` after).
    """
    return len(read_zsm_ids(output_dir, pattern))


def zsm_required_from_env() -> bool:
    """Read ``POAFF_ZSM_REQUIRED`` with the same truthy set as the entrypoint."""
    return os.environ.get("POAFF_ZSM_REQUIRED", "").strip().lower() in (
        "1", "true", "yes", "on",
    )


def _find_asset(output_dir: Path, pattern: str):
    """Return ``(path, error)`` for the single _POAFF file matching *pattern*."""
    poaff_dir = Path(output_dir) / "_POAFF"
    if not poaff_dir.exists():
        return None, "missing"
    matches = sorted(p for p in poaff_dir.glob(pattern) if p.is_file())
    if not matches:
        return None, "missing"
    if len(matches) > 1:
        return None, "ambiguous ({0})".format(
            ", ".join(p.name for p in matches)
        )
    return matches[0], None


def _geojson_features(path: Path) -> list:
    data = json.loads(_asset_text(path))
    if not isinstance(data, dict) or not isinstance(data.get("features"), list):
        raise ValueError("missing features list in {0}".format(Path(path).name))
    return data["features"]


def _is_zsm_feature(feature: object) -> bool:
    if not isinstance(feature, dict):
        return False
    properties = feature.get("properties")
    if not isinstance(properties, dict):
        return False
    for key in ("id", "GUId", "UId"):
        value = properties.get(key)
        if isinstance(value, str) and ZSM_ID_RE.search(value):
            return True
    return False


def _openair_blocks(path: Path) -> list:
    text = _asset_text(path).replace("\r\n", "\n").replace("\r", "\n")
    blocks = [block.strip("\n") for block in re.split(r"\n\s*\n", text.strip())]
    return [block for block in blocks if block.lstrip().startswith("AC ")]


def _layout_consistency_error(
    label: str,
    combined_path: Path,
    aip_path: Path,
    zsm_path: Path,
) -> Optional[str]:
    try:
        if combined_path.suffix.lower() == ".geojson":
            combined = _geojson_features(combined_path)
            aip = _geojson_features(aip_path)
            zsm = _geojson_features(zsm_path)
            combined_zsm = [row for row in combined if _is_zsm_feature(row)]
            combined_aip = [row for row in combined if not _is_zsm_feature(row)]
            if combined_aip != aip:
                return (
                    "ZSM AIP-only {0} output does not equal the combined output "
                    "without ZSM rows".format(label)
                )
            if combined_zsm != zsm:
                return (
                    "ZSM ZSM-only {0} output does not equal the combined ZSM "
                    "rows".format(label)
                )
        else:
            combined = _openair_blocks(combined_path)
            aip = _openair_blocks(aip_path)
            zsm = _openair_blocks(zsm_path)
            combined_zsm = [
                block for block in combined if ZSM_ID_RE.search(block)
            ]
            combined_aip = [
                block for block in combined if not ZSM_ID_RE.search(block)
            ]
            if combined_aip != aip:
                return (
                    "ZSM AIP-only {0} output does not equal the combined output "
                    "without ZSM rows".format(label)
                )
            if combined_zsm != zsm:
                return (
                    "ZSM ZSM-only {0} output does not equal the combined ZSM "
                    "rows".format(label)
                )
    except (OSError, ValueError) as exc:
        return "ZSM {0} output cannot be compared ({1})".format(label, exc)
    return None


def _id_mismatch_error(label: str, kind: str, actual: set, expected: set) -> str:
    missing = len(expected - actual)
    extra = len(actual - expected)
    return "ZSM {0} {1} output has {2} LFZSMDSTAC ids, expected {3} (missing {4}, unexpected {5})".format(
        kind, label, len(actual), len(expected), missing, extra
    )


def zsm_output_error(output_dir: Path, required: bool = False) -> Optional[str]:
    """Return why a required ZSM layer is missing or inconsistent.

    Layout A checks the combined, AIP-only and ZSM-only siblings of the main
    global VFR and free-flight files. This catches a stale image (no summary),
    a KML with rejected zones, missing ids in the combined files, ZSM ids in
    AIP-only files, wrong ZSM ids in ZSM-only files, and content drift between
    the three variants.
    """
    if not required:
        return None

    summary, summary_error = load_zsm_summary(output_dir)
    if summary_error == "missing":
        return "zsm-summary.json is missing (stale image or ZSM disabled)"
    if summary_error:
        return "zsm-summary.json is {0}".format(summary_error)
    if summary.get("status") != "ok":
        return "ZSM source status is {0!r}".format(summary.get("status"))

    skipped = summary.get("skipped") or []
    invalid = [
        item
        for item in skipped
        if not isinstance(item, dict) or item.get("kind") != "inactive"
    ]
    if invalid:
        return "ZSM KML rejected {0} invalid zone(s)".format(len(invalid))

    expected = summary.get("count")
    if not isinstance(expected, int) or expected <= 0:
        return "ZSM summary has no valid count"

    raw_ids = summary.get("ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        return "ZSM summary has no valid ids"
    expected_ids = set()
    for value in raw_ids:
        if not isinstance(value, str) or not ZSM_ID_RE.fullmatch(value):
            return "ZSM summary has invalid id {0!r}".format(value)
        expected_ids.add(value)
    if len(expected_ids) != len(raw_ids):
        return "ZSM summary ids are duplicated"
    if len(expected_ids) != expected:
        return "ZSM summary lists {0} ids for {1} zones".format(
            len(expected_ids), expected
        )

    for label, combined_pattern, aip_pattern, zsm_pattern in ZSM_LAYOUT_ASSETS:
        combined_path, error = _find_asset(output_dir, combined_pattern)
        if error:
            return "ZSM combined {0} output is {1}".format(label, error)
        aip_path, error = _find_asset(output_dir, aip_pattern)
        if error:
            return "ZSM AIP-only {0} output is {1}".format(label, error)
        zsm_path, error = _find_asset(output_dir, zsm_pattern)
        if error:
            return "ZSM ZSM-only {0} output is {1}".format(label, error)

        combined_ids = zsm_ids_in_text(_asset_text(combined_path))
        if combined_ids != expected_ids:
            return _id_mismatch_error(
                label, "combined", combined_ids, expected_ids
            )

        aip_ids = zsm_ids_in_text(_asset_text(aip_path))
        if aip_ids:
            return "ZSM AIP-only {0} output has {1} LFZSMDSTAC ids, expected none".format(
                label, len(aip_ids)
            )

        zsm_ids = zsm_ids_in_text(_asset_text(zsm_path))
        if zsm_ids != expected_ids:
            return _id_mismatch_error(label, "ZSM-only", zsm_ids, expected_ids)

        problem = _layout_consistency_error(
            label, combined_path, aip_path, zsm_path
        )
        if problem:
            return problem
    return None


def append_zsm_note(release_body: str, output_dir: Path) -> str:
    """Append the ZSM provenance/warning to a GitHub release body."""
    release_body = release_body or ""
    summary = read_zsm_summary(output_dir)
    if not summary:
        return release_body

    status = summary.get("status")
    if status == "ok":
        count = summary.get("count")
        count_text = str(count) if isinstance(count, int) else "unknown"
        unit = "zone" if count == 1 else "zones"
        source = summary.get("source") or "stac"
        kml_url = summary.get("kml_url")
        if source == "stac":
            source_text = "the STAC KML"
        elif kml_url:
            source_text = "the KML {0}".format(kml_url)
        else:
            source_text = "a KML file"
        edition = summary.get("edition")
        edition_text = " (edition {0})".format(edition) if edition else ""
        note = "ZSM: {0} {1} from {2}{3}, fetched {4}.".format(
            count_text,
            unit,
            source_text,
            edition_text,
            summary.get("generated_at") or "unknown",
        )
        skipped = summary.get("skipped")
        if isinstance(skipped, list) and skipped:
            invalid = [
                item
                for item in skipped
                if not isinstance(item, dict) or item.get("kind") != "inactive"
            ]
            inactive = len(skipped) - len(invalid)
            if invalid:
                note += " {0} invalid zone(s) skipped.".format(len(invalid))
            if inactive:
                note += " {0} inactive zone(s) skipped.".format(inactive)
        note += " " + ZSM_LAYOUT_FILE_NOTE
    elif status == "failed":
        note = (
            "⚠️ ZSM: source unavailable ({0}); this release has no ZSM "
            "(the existing global files are AIP only; no -zsm siblings)."
        ).format(summary.get("error") or "unknown error")
    else:
        return release_body

    if release_body.strip():
        return release_body.rstrip() + "\n\n" + note
    return note


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def collect_release_files(output_dir: Path) -> list:
    """Return paths of files that should be uploaded to a GitHub release."""
    results = []
    poaff_dir = output_dir / "_POAFF"
    if not poaff_dir.exists():
        return results
    for p in sorted(poaff_dir.rglob("*")):
        if p.is_file() and RELEASE_FILENAME_RE.match(p.name):
            results.append(p)
    return results


def rename_output_files(output_dir: Path, prefix: str) -> None:
    """Replace the 'global@' prefix with *prefix*@ in every output file."""
    poaff_dir = output_dir / "_POAFF"
    if not poaff_dir.exists():
        return
    for p in list(poaff_dir.rglob("*")):
        if p.is_file() and p.name.startswith("global@"):
            p.rename(p.parent / p.name.replace("global@", f"{prefix}@", 1))


def create_github_release(
    release_files: list,
    github_token: str,
    repo: str,
    tag: str,
    release_name: str,
    release_body: str,
    is_latest: bool = False,
) -> dict:
    """Create a GitHub release and upload airspace assets.

    Returns a dict with 'release_url', 'uploaded', and 'failed' keys.
    """
    headers = {
        "Authorization": f"token {github_token}",
        "Accept": "application/vnd.github.v3+json",
    }

    payload = {
        "tag_name": tag,
        "name": release_name,
        "body": release_body,
    }
    if is_latest:
        payload["make_latest"] = "true"
    else:
        payload["make_latest"] = "false"

    resp = requests.post(
        f"https://api.github.com/repos/{repo}/releases",
        json=payload,
        headers=headers,
        timeout=30,
    )
    if resp.status_code not in (200, 201):
        return {"error": f"GitHub API error: {resp.text}"}

    release_info = resp.json()
    upload_url_base = (
        f"https://uploads.github.com/repos/{repo}/releases/{release_info['id']}/assets"
    )

    uploaded = []
    failed = []

    for file_path in release_files:
        content_type = {
            ".geojson": "application/geo+json",
            ".txt": "text/plain",
            ".kml": "application/vnd.google-earth.kml+xml",
        }.get(file_path.suffix.lower(), "application/octet-stream")

        try:
            with open(file_path, "rb") as fh:
                up = requests.post(
                    f"{upload_url_base}?name={file_path.name}",
                    data=fh.read(),
                    headers={**headers, "Content-Type": content_type},
                    timeout=120,
                )
            if up.status_code in (200, 201):
                uploaded.append(file_path.name)
            else:
                failed.append({"file": file_path.name, "error": up.text})
        except Exception as exc:  # pylint: disable=broad-except
            failed.append({"file": file_path.name, "error": str(exc)})

    return {
        "release_url": release_info["html_url"],
        "uploaded_count": len(uploaded),
        "failed_count": len(failed),
        "uploaded": uploaded,
        "failed": failed,
    }


def find_release(repo: str, tag: str, github_token: str) -> Optional[dict]:
    """Return the GitHub release for *tag*, or None when it does not exist."""
    resp = requests.get(
        f"https://api.github.com/repos/{repo}/releases/tags/{tag}",
        headers={
            "Authorization": f"token {github_token}",
            "Accept": "application/vnd.github.v3+json",
        },
        timeout=15,
    )
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json()
