"""Read the official STAC ZSM KML feed.

The STAC publishes the "ZSM tampon" KML from its ZSM page. The KML is a
snapshot: the file name carries the edition month/year. It contains one
``Placemark`` per ZSM buffer, with ``id_zsm_tampon`` and ``code_zsm`` in
``ExtendedData`` and a WGS84 polygon.
"""

import http.client
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple
from urllib.parse import urljoin, urlparse

STAC_ZSM_PAGE_URL = "https://www.stac.aviation-civile.gouv.fr/fr/zsm"
USER_AGENT = (
    "poaff-as-a-service-zsm/1.0 "
    "(+https://github.com/dprslt/poaff-as-a-service)"
)

MAX_KML_BYTES = 20 * 1024 * 1024
_KML_LINK_RE = re.compile(r"""href=["']([^"']*\.kml[^"']*)["']""", re.IGNORECASE)
_EDITION_RE = re.compile(r"__kml__(\d{2})__(\d{4})")
_ALLOWED_HOSTS = {
    "stac.aviation-civile.gouv.fr",
    "www.stac.aviation-civile.gouv.fr",
}

Point = Tuple[float, float]


@dataclass(frozen=True)
class StacZone:
    """One STAC ZSM buffer, ready to be written as AIXM."""

    stac_id: str
    code: str
    species: str
    h_max: Optional[str]
    h_survol_m: Optional[str]
    points: Tuple[Point, ...]


@dataclass(frozen=True)
class SkippedZone:
    """A Placemark the parser deliberately refused.

    ``kind`` is ``"invalid"`` for a malformed/unsupported zone and
    ``"inactive"`` for a legitimately inactive one, so a required release can
    reject the former while accepting the latter.
    """

    stac_id: str
    reason: str
    kind: str = "invalid"


@dataclass(frozen=True)
class ParseReport:
    """Valid zones and the rejected Placemarks with their reasons."""

    zones: Tuple[StacZone, ...]
    skipped: Tuple[SkippedZone, ...]


def _sleep_before_retry(attempt: int) -> None:
    time.sleep(min(2 ** attempt, 5))


def fetch_bytes(
    url: str,
    timeout: int = 60,
    retries: int = 3,
    max_bytes: int = MAX_KML_BYTES,
) -> bytes:
    """Download *url* with retries, a size cap and a descriptive User-Agent."""
    last_error: Optional[BaseException] = None
    for attempt in range(max(1, retries)):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ValueError(
                    "Response from {0} is larger than {1} bytes".format(url, max_bytes)
                )
            return data
        except urllib.error.HTTPError as exc:
            last_error = exc
            retryable = exc.code == 429 or exc.code >= 500
            if retryable and attempt + 1 < retries:
                _sleep_before_retry(attempt)
                continue
            raise
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            http.client.HTTPException,
        ) as exc:
            last_error = exc
            if attempt + 1 < retries:
                _sleep_before_retry(attempt)
                continue
            raise
    raise last_error  # type: ignore[misc]


def fetch_text(
    url: str,
    timeout: int = 60,
    retries: int = 3,
    max_bytes: int = MAX_KML_BYTES,
) -> str:
    return fetch_bytes(
        url, timeout=timeout, retries=retries, max_bytes=max_bytes
    ).decode("utf-8", errors="replace")


def _is_allowed_host(hostname: Optional[str], page_host: Optional[str]) -> bool:
    if not hostname:
        return False
    if page_host and hostname == page_host:
        return True
    if hostname in _ALLOWED_HOSTS:
        return True
    return hostname.endswith(".stac.aviation-civile.gouv.fr")


def find_kml_url(page_html: str, page_url: str = STAC_ZSM_PAGE_URL) -> str:
    """Return the newest ZSM KML link from the STAC page HTML."""
    page_host = urlparse(page_url).hostname

    candidates = []
    for link in _KML_LINK_RE.findall(page_html):
        if "zsm" not in link.lower():
            continue
        candidate = urljoin(page_url, link)
        parsed = urlparse(candidate)
        if parsed.scheme != "https" or not _is_allowed_host(
            parsed.hostname, page_host
        ):
            continue
        candidates.append(candidate)

    if not candidates:
        raise ValueError("No ZSM KML link found on the STAC page")

    candidates.sort(
        key=lambda candidate: (
            extract_edition(candidate) or "",
            "zsm_tampon" in candidate.lower(),
            candidate,
        ),
        reverse=True,
    )
    return candidates[0]


def load_kml(
    source: str,
    timeout: int = 60,
    retries: int = 3,
    max_bytes: int = MAX_KML_BYTES,
) -> bytes:
    """Read a KML from an HTTP(S) URL or a local path, with a size cap."""
    if source.lower().startswith(("http://", "https://")):
        return fetch_bytes(
            source, timeout=timeout, retries=retries, max_bytes=max_bytes
        )

    path = Path(source)
    size = path.stat().st_size
    if size > max_bytes:
        raise ValueError(
            "KML file {0} is larger than {1} bytes".format(source, max_bytes)
        )
    return path.read_bytes()


def extract_edition(source: str) -> Optional[str]:
    """Return ``YYYY-MM`` from a STAC KML name/URL, or ``None``."""
    match = _EDITION_RE.search(source or "")
    if not match:
        return None
    month, year = match.group(1), match.group(2)
    if not 1 <= int(month) <= 12:
        return None
    return "{0}-{1}".format(year, month)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _clean_text(value: Optional[str]) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _parse_points(text: Optional[str]) -> Tuple[Tuple[Point, ...], Optional[str]]:
    """Return ``(points, error)`` and never silently drop a bad vertex."""
    if not text:
        return (), "missing coordinates"
    points = []
    for token in text.split():
        parts = token.split(",")
        if len(parts) < 2:
            return (), "invalid coordinate token {0!r}".format(token)
        try:
            lon, lat = float(parts[0]), float(parts[1])
        except ValueError:
            return (), "invalid coordinate token {0!r}".format(token)
        if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
            return (), "coordinate out of range: {0!r}".format(token)
        points.append((lon, lat))
    if len(set(points)) < 3:
        return (), "fewer than 3 distinct points"
    if points[0] != points[-1]:
        points.append(points[0])
    return tuple(points), None


def parse_kml_report(data: bytes) -> ParseReport:
    """Parse the STAC KML strictly and report refused Placemarks."""
    if len(data) > MAX_KML_BYTES:
        raise ValueError(
            "KML is larger than {0} bytes".format(MAX_KML_BYTES)
        )
    upper_data = data.upper()
    if b"<!DOCTYPE" in upper_data or b"<!ENTITY" in upper_data:
        raise ValueError("KML must not contain a DOCTYPE or ENTITY declaration")

    try:
        root = ET.fromstring(data)
    except (ET.ParseError, LookupError) as exc:
        raise ValueError("Invalid STAC KML: {0}".format(exc)) from exc

    zones = []
    skipped = []
    seen_ids = set()
    for placemark in root.iter():
        if _local_name(placemark.tag) != "Placemark":
            continue

        simple_data: Dict[str, str] = {}
        coordinates: Optional[str] = None
        polygon_count = 0
        has_inner_boundary = False
        has_multi_geometry = False
        for element in placemark.iter():
            local_name = _local_name(element.tag)
            if local_name == "SimpleData":
                name = element.get("name")
                if name:
                    simple_data[name] = _clean_text(element.text)
            elif local_name == "coordinates" and coordinates is None:
                coordinates = element.text
            elif local_name == "Polygon":
                polygon_count += 1
            elif local_name == "innerBoundaryIs":
                has_inner_boundary = True
            elif local_name == "MultiGeometry":
                has_multi_geometry = True

        stac_id = simple_data.get("id_zsm_tampon", "")
        if not stac_id:
            skipped.append(SkippedZone("", "missing id_zsm_tampon"))
            continue
        if stac_id in seen_ids:
            skipped.append(
                SkippedZone(stac_id, "duplicate id_zsm_tampon", kind="invalid")
            )
            continue
        seen_ids.add(stac_id)
        if has_multi_geometry:
            skipped.append(SkippedZone(stac_id, "MultiGeometry is not supported"))
            continue
        if has_inner_boundary:
            skipped.append(SkippedZone(stac_id, "inner boundaries are not supported"))
            continue
        if polygon_count != 1:
            skipped.append(
                SkippedZone(
                    stac_id,
                    "expected one Polygon, found {0}".format(polygon_count),
                )
            )
            continue
        actif = simple_data.get("actif")
        if actif not in (None, "", "1"):
            skipped.append(
                SkippedZone(
                    stac_id,
                    "inactive zone (actif={0})".format(actif),
                    kind="inactive",
                )
            )
            continue

        points, error = _parse_points(coordinates)
        if error:
            skipped.append(SkippedZone(stac_id, error))
            continue

        zones.append(
            StacZone(
                stac_id=stac_id,
                code=simple_data.get("code_zsm", ""),
                species=simple_data.get("espece", "") or "Gypaète barbu",
                h_max=simple_data.get("h_max") or None,
                h_survol_m=simple_data.get("h_survol_m") or None,
                points=points,
            )
        )

    return ParseReport(tuple(zones), tuple(skipped))


def parse_kml(data: bytes) -> Tuple[StacZone, ...]:
    """Parse the STAC KML and return its valid ZSM buffers."""
    report = parse_kml_report(data)
    if not report.zones:
        raise ValueError("STAC KML contains no valid ZSM zones")
    return report.zones
