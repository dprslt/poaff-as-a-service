"""Entrypoint-side helper: turn the ZSM settings into a POAFF CLI input."""

from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple

from .prepare import now_iso, prepare_zsm, write_summary
from .stac_kml import STAC_ZSM_PAGE_URL


def _env_bool(value: Optional[str], default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("1", "yes", "true", "on")


def _env_int(value: Optional[str], default: int) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _is_disabled(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in ("0", "false", "no", "off", "none")


def has_invalid_skips(summary: Dict[str, object]) -> bool:
    """Whether the KML contained malformed/unsupported (not merely inactive) zones."""
    skipped = summary.get("skipped")
    if not isinstance(skipped, list):
        return False
    return any(
        not isinstance(item, dict) or item.get("kind") != "inactive"
        for item in skipped
    )


def _effective_source(source: str, kml_source: Optional[str]) -> str:
    if not kml_source or source != "stac":
        return source
    if kml_source.lower().startswith(("http://", "https://")):
        return "url"
    return "file"


def prepare_zsm_inputs(
    input_dir: Path,
    output_dir: Path,
    environ: Mapping[str, str],
) -> Tuple[Optional[str], Dict[str, object]]:
    """Prepare the ZSM AIXM file and its ``zsm-summary.json``.

    Returns ``(path_or_none, summary)``. A fetch/parse failure is reported as
    ``status == "failed"`` instead of raising; the caller decides whether the
    run must stop (``summary["required"]``).
    """
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    required = _env_bool(environ.get("POAFF_ZSM_REQUIRED"), False)
    source = _effective_source(
        (environ.get("POAFF_ZSM_SOURCE") or "stac").strip().lower(),
        environ.get("POAFF_ZSM_KML") or None,
    )
    page_url = environ.get("POAFF_ZSM_PAGE_URL") or STAC_ZSM_PAGE_URL
    summary: Dict[str, object] = {
        "status": "skipped",
        "source": source,
        "page_url": page_url,
        "kml_url": None,
        "edition": None,
        "count": 0,
        "ids": [],
        "skipped": [],
        "generated_at": now_iso(),
        "output": None,
        "required": required,
    }

    if _is_disabled(environ.get("POAFF_ZSM")) or source in ("none", "off"):
        write_summary(output_dir / "zsm-summary.json", summary)
        return None, summary

    try:
        kml_source = environ.get("POAFF_ZSM_KML") or None
        if source in ("file", "local") and not kml_source:
            raise ValueError("POAFF_ZSM_SOURCE=file requires POAFF_ZSM_KML")

        input_dir.mkdir(parents=True, exist_ok=True)
        output_path = input_dir / "zsm_aixm45.xml"
        summary = prepare_zsm(
            output_path,
            page_url=page_url,
            kml_source=kml_source,
            timeout=_env_int(environ.get("POAFF_ZSM_TIMEOUT"), 60),
        )
        summary["source"] = source
        summary["required"] = required
        summary.setdefault("skipped", [])
        write_summary(output_dir / "zsm-summary.json", summary)
        return str(output_path), summary
    except Exception as exc:  # pylint: disable=broad-except
        summary = {
            "status": "failed",
            "source": source,
            "page_url": page_url,
            "kml_url": environ.get("POAFF_ZSM_KML") or None,
            "edition": None,
            "count": 0,
            "ids": [],
            "skipped": [],
            "generated_at": now_iso(),
            "output": None,
            "required": required,
            "error": str(exc),
        }
        write_summary(output_dir / "zsm-summary.json", summary)
        return None, summary
