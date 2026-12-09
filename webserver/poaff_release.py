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


def read_zsm_summary(output_dir: Path) -> Optional[dict]:
    """Read the entrypoint's ZSM report, or ``None`` when it was not written."""
    path = Path(output_dir) / ZSM_SUMMARY_FILE
    if not path.exists():
        return None
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return summary if isinstance(summary, dict) else None


def count_zsm_ids(
    output_dir: Path, pattern: str = "*@airspaces-vfr.geojson"
) -> int:
    """Count distinct ``LFZSMDSTAC*`` ids in release files matching *pattern*.

    The leading ``*`` makes this independent of the output prefix
    (``global@`` before ``rename_output_files``, ``aip-MM-YY@`` after).
    """
    poaff_dir = Path(output_dir) / "_POAFF"
    if not poaff_dir.exists():
        return 0
    ids = set()
    for path in poaff_dir.glob(pattern):
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            ids.update(re.findall(r"LFZSMDSTAC\d+", text))
    return len(ids)


def zsm_required_from_env() -> bool:
    """Read ``POAFF_ZSM_REQUIRED`` with the same truthy set as the entrypoint."""
    return os.environ.get("POAFF_ZSM_REQUIRED", "").strip().lower() in (
        "1", "true", "yes", "on",
    )


def zsm_output_error(output_dir: Path, required: bool = False) -> Optional[str]:
    """Return why a required ZSM layer is missing from *output_dir*.

    This catches a stale image (no summary), a KML with rejected zones, and a
    pipeline regression where the VFR or free-flight asset carries fewer ids
    than the summary.
    """
    if not required:
        return None

    summary = read_zsm_summary(output_dir)
    if not summary:
        return "zsm-summary.json is missing (stale image or ZSM disabled)"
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

    for label, pattern in (
        ("VFR", "*@airspaces-vfr.geojson"),
        ("free-flight", "*@airspaces-freeflight.geojson"),
    ):
        actual = count_zsm_ids(output_dir, pattern)
        if actual < expected:
            return "ZSM {0} output has {1} LFZSMDSTAC ids, expected at least {2}".format(
                label, actual, expected
            )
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
    elif status == "failed":
        note = "⚠️ ZSM: source unavailable ({0}); this release has no ZSM.".format(
            summary.get("error") or "unknown error"
        )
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
