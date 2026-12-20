"""Fetch the STAC ZSM KML and turn it into the AIXM file POAFF consumes.

Usage::

    python -m zsm.prepare --output ../input/ZSMs/zsm_aixm45.xml

The caller may pass ``--kml`` with a local path or direct KML URL, which is
useful for tests and for pinning a known edition.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

from .aixm import write_aixm
from .stac_kml import (
    STAC_ZSM_PAGE_URL,
    extract_edition,
    fetch_text,
    find_kml_url,
    load_kml,
    parse_kml_report,
)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def prepare_zsm(
    output_path: Path,
    page_url: str = STAC_ZSM_PAGE_URL,
    kml_source: Optional[str] = None,
    timeout: int = 60,
) -> Dict[str, object]:
    """Fetch/parse the STAC ZSM feed and write *output_path*.

    Returns a summary dict suitable for ``zsm-summary.json`` and for the
    release body. Raises on any fetch/parse/write error; the caller decides
    whether that is fatal.
    """
    if kml_source:
        kml_url = kml_source
    else:
        page_html = fetch_text(page_url, timeout=timeout)
        kml_url = find_kml_url(page_html, page_url)

    data = load_kml(kml_url, timeout=timeout)
    report = parse_kml_report(data)
    skipped = [
        {"id": item.stac_id, "reason": item.reason, "kind": item.kind}
        for item in report.skipped
    ]
    if not report.zones:
        reasons = "; ".join(
            "{0}: {1}".format(item.stac_id or "?", item.reason)
            for item in report.skipped[:5]
        )
        raise ValueError(
            "STAC KML contains no valid ZSM zones"
            + (": " + reasons if reasons else "")
        )

    edition = extract_edition(kml_url)
    write_aixm(
        Path(output_path),
        report.zones,
        source=kml_url,
        edition=edition,
    )

    if not kml_source:
        source = "stac"
    elif kml_source.lower().startswith(("http://", "https://")):
        source = "url"
    else:
        source = "file"

    return {
        "status": "ok",
        "source": source,
        "page_url": page_url,
        "kml_url": kml_url,
        "edition": edition,
        "count": len(report.zones),
        "ids": ["LFZSMDSTAC{0}".format(zone.stac_id) for zone in report.zones],
        "skipped": skipped,
        "generated_at": now_iso(),
        "output": str(output_path),
    }


def write_summary(path: Path, summary: Dict[str, object]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__ or "STAC ZSM import")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--page-url", default=STAC_ZSM_PAGE_URL)
    parser.add_argument(
        "--kml",
        help="Local KML path or direct KML URL (skips the STAC page lookup)",
    )
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()

    try:
        summary = prepare_zsm(
            output_path=args.output,
            page_url=args.page_url,
            kml_source=args.kml,
            timeout=args.timeout,
        )
    except Exception as exc:  # pylint: disable=broad-except
        print("ERROR: STAC ZSM import failed: {0}".format(exc), file=sys.stderr)
        sys.exit(1)

    if args.summary:
        write_summary(args.summary, summary)
    # The summary file stays UTF-8; the console print is ASCII-safe for Windows.
    print(json.dumps(summary, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
