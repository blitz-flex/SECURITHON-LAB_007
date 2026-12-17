"""Resolve unambiguous archive brands through Wikidata and Wikimedia Commons."""

import asyncio
import time
from urllib.parse import urlsplit

import httpx

_WIKIDATA = "https://www.wikidata.org/w/api.php"
_COMMONS = "https://commons.wikimedia.org/w/api.php"
_USER_AGENT = "SecurithonLab-Archive/1.0 (https://github.com/blitz-flex/SECURITHON-LAB_007)"
_cache: dict[str, tuple[float, str | None]] = {}
_lookup_lock = asyncio.Lock()
_retry_after = 0.0


async def _api(client: httpx.AsyncClient, url: str, **params) -> dict:
    response = await client.get(url, params={"format": "json", **params})
    response.raise_for_status()
    data = response.json()
    if "error" in data:
        raise ValueError("Wikimedia returned an API error")
    return data


def _current_claims(claims: dict, name: str) -> list[str]:
    statements = [
        statement for statement in claims.get(name, [])
        if statement.get("rank") != "deprecated" and "P582" not in statement.get("qualifiers", {})
    ]
    preferred = [statement for statement in statements if statement.get("rank") == "preferred"]
    values = [statement["mainsnak"]["datavalue"]["value"] for statement in (preferred or statements)
              if "datavalue" in statement.get("mainsnak", {})]
    return [value for value in values if isinstance(value, str)]


async def _find_logo(client: httpx.AsyncClient, vendor: str) -> str | None:
    search = await _api(client, _WIKIDATA, action="wbsearchentities", search=vendor, language="en", type="item")
    matches = {item["id"] for item in search["search"] if item["label"].casefold() == vendor.casefold()}
    if len(matches) != 1:
        return None
    entity_id = matches.pop()
    entity = await _api(client, _WIKIDATA, action="wbgetentities", ids=entity_id, props="claims")
    claims = entity["entities"][entity_id].get("claims", {})
    if not any(
        (site := urlsplit(value)).scheme in {"http", "https"} and site.hostname
        for value in _current_claims(claims, "P856")
    ):
        return None
    logos = set(_current_claims(claims, "P154"))
    if len(logos) != 1:
        return None

    image = await _api(
        client, _COMMONS, action="query", formatversion=2, titles=f"File:{logos.pop()}",
        prop="imageinfo", iiprop="url|extmetadata", iiurlwidth=160,
        iiextmetadatafilter="LicenseShortName|AttributionRequired",
    )
    info = image["query"]["pages"][0].get("imageinfo", [])
    if not info:
        return None
    metadata = info[0].get("extmetadata", {})
    license_name = metadata.get("LicenseShortName", {}).get("value", "").casefold()
    if license_name not in {"public domain", "cc0", "cc0 1.0"}:
        return None
    if str(metadata.get("AttributionRequired", {}).get("value", "")).casefold() == "true":
        return None
    thumbnail = info[0].get("thumburl", "")
    url = urlsplit(thumbnail)
    if (url.scheme == "https" and url.netloc in {"upload.wikimedia.org", "thumb.wikimedia.org"}
            and url.path.startswith("/wikipedia/commons/")):
        return url._replace(query="", fragment="").geturl()
    return None


async def resolve_vendor_logo(vendor: str) -> str | None:
    """Share one bounded lookup at a time and cache misses as well as hits."""
    global _retry_after
    key = vendor.casefold()
    try:
        async with asyncio.timeout(8), _lookup_lock:
            now = time.monotonic()
            cached = _cache.get(key)
            if cached and cached[0] > now:
                return cached[1]
            if now < _retry_after:
                return None
            try:
                async with httpx.AsyncClient(timeout=3, headers={"User-Agent": _USER_AGENT}) as client:
                    logo = await _find_logo(client, vendor)
            except (httpx.HTTPError, ValueError, KeyError, IndexError, AttributeError, TypeError):
                # Avoid retrying every unknown vendor during an upstream outage.
                _retry_after = time.monotonic() + 60
                return None
            if len(_cache) >= 512:
                _cache.pop(next(iter(_cache)))
            _cache[key] = (time.monotonic() + (86400 if logo else 3600), logo)
            return logo
    except TimeoutError:
        return None
