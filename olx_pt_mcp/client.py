"""Thin client for OLX.pt (unofficial web API + embedded page state).

Two data sources are used:

1. ``https://www.olx.pt/api/v1/offers/`` — the JSON API the search page uses.
   Returns offer cards including CDN photo link templates.
2. The listing HTML page — the full ad object is embedded in
   ``window.__PRERENDERED_STATE__`` (double-JSON-encoded). This is used for
   per-listing details and full-size photo URLs.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

from curl_cffi import requests as curl_requests
from curl_cffi.requests.exceptions import RequestException

BASE_URL = "https://www.olx.pt"
SEARCH_API = f"{BASE_URL}/api/v1/offers/"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
DEFAULT_TIMEOUT = 20.0
DOWNLOAD_TIMEOUT = 60.0
MAX_PAGE_SIZE = 50

_PRERENDER_RE = re.compile(r'window\.__PRERENDERED_STATE__=\s*"((?:[^"\\]|\\.)*)"')
_CDN_SIZE_RE = re.compile(r"([;?]s=)\d+x\d+")
_SIZE_RE = re.compile(r"^(\d{2,4})x(\d{2,4})$")
_TAG_RE = re.compile(r"<[^>]+>")

_CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}


class OlxError(RuntimeError):
    """Raised when OLX returns something unexpected."""


def strip_html(text: str | None, limit: int = 4000) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = _TAG_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def parse_size(size: str | None) -> tuple[int, int] | None:
    """Validate a ``WIDTHxHEIGHT`` string, e.g. ``1024x768``."""
    if not size:
        return None
    m = _SIZE_RE.match(size.strip().lower())
    if not m:
        raise OlxError(f"invalid size {size!r}, expected WIDTHxHEIGHT like 1024x768")
    return int(m.group(1)), int(m.group(2))


def fill_template(link: str, width: int, height: int) -> str:
    """Fill ``{width}``/``{height}`` placeholders in a CDN link template."""
    return link.replace("{width}", str(width)).replace("{height}", str(height))


def resize_cdn_url(url: str, width: int, height: int) -> str:
    """Rewrite the ``;s=WxH`` directive of an apollo.olxcdn.com image URL."""
    if "apollo.olxcdn.com" not in url:
        return url
    return _CDN_SIZE_RE.sub(lambda m: f"{m.group(1)}{width}x{height}", url)


def _parse_offer_price(offer: dict[str, Any]) -> dict[str, Any] | None:
    for param in offer.get("params") or []:
        if param.get("key") != "price":
            continue
        value = param.get("value") or {}
        return {
            "amount": value.get("value"),
            "currency": value.get("currency"),
            "label": value.get("label"),
            "negotiable": value.get("negotiable"),
        }
    return None


def _normalize_offer(offer: dict[str, Any]) -> dict[str, Any]:
    location = offer.get("location") or {}
    city = (location.get("city") or {}).get("name")
    region = (location.get("region") or {}).get("name")
    location_str = ", ".join(part for part in (city, region) if part) or None

    photos = []
    for photo in offer.get("photos") or []:
        link = photo.get("link")
        if not link:
            continue
        photos.append(
            fill_template(
                link,
                int(photo.get("width") or 640),
                int(photo.get("height") or 480),
            )
        )

    promotion = offer.get("promotion") or {}
    return {
        "id": offer.get("id"),
        "url": offer.get("url"),
        "title": strip_html(offer.get("title"), 200),
        "price": _parse_offer_price(offer),
        "condition": next(
            (
                (p.get("value") or {}).get("label")
                for p in offer.get("params") or []
                if p.get("key") == "state"
            ),
            None,
        ),
        "location": location_str,
        "created_time": offer.get("created_time"),
        "promoted": bool(promotion.get("top_ad") or promotion.get("highlighted")),
        "thumbnail": photos[0] if photos else None,
        "photo_count": len(photos),
        "photos": photos,
    }


class OlxClient:
    """Synchronous OLX.pt client built on httpx."""

    def __init__(self, timeout: float = DEFAULT_TIMEOUT) -> None:
        self._headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
            "Accept-Language": "pt-PT,pt;q=0.9,en;q=0.5",
        }
        self._timeout = timeout
        # curl_cffi impersonates Chrome's TLS fingerprint; OLX's CloudFront
        # rejects plain httpx/urllib clients with 403.
        self._client = curl_requests.Session(
            impersonate="chrome", timeout=timeout, headers=self._headers
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "OlxClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ search

    def search(
        self,
        query: str,
        *,
        max_results: int = 20,
        category_id: int | None = None,
        sort_by: str | None = None,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Search listings via the offers API. Returns {total, listings:[...]}."""
        limit = max(1, min(int(max_results), MAX_PAGE_SIZE))
        params: dict[str, Any] = {
            "query": query,
            "limit": limit,
            "offset": max(0, int(offset)),
        }
        if category_id is not None:
            params["category_id"] = int(category_id)
        if sort_by:
            params["sort_by"] = sort_by

        resp = self._client.get(SEARCH_API, params=params)
        if resp.status_code != 200:
            raise OlxError(f"search failed: HTTP {resp.status_code} {resp.reason_phrase}")
        payload = resp.json()

        listings = [_normalize_offer(o) for o in payload.get("data") or []]
        metadata = payload.get("metadata") or {}
        total = metadata.get("visible_total_count") or metadata.get("total_elements")
        return {"total": total, "returned": len(listings), "listings": listings}

    # ----------------------------------------------------------------- listing

    def get_listing(self, url_or_id: str | int) -> dict[str, Any]:
        """Fetch one listing's details from its HTML page state.

        Numeric IDs are first resolved to their canonical slug URL via the
        search API (``?query=<id>``), because OLX only server-renders the ad
        state on full slug URLs.
        """
        value = str(url_or_id).strip()
        if value.isdigit():
            offer = self._find_offer_by_id(int(value))
            if offer is None:
                raise OlxError(f"no active listing found with id {value}")
            url = offer["url"]
        else:
            url = self._listing_url(value)

        resp = self._client.get(url)
        if resp.status_code != 200:
            raise OlxError(f"listing fetch failed: HTTP {resp.status_code} for {url}")

        match = _PRERENDER_RE.search(resp.text)
        if match:
            try:
                state = json.loads(json.loads(f'"{match.group(1)}"'))
            except (ValueError, TypeError):
                state = {}
            ad = (state.get("ad") or {}).get("ad")
            if ad:
                return self._normalize_ad(ad, fallback_url=url)

        # Page state missing (e.g. resolved URL still client-rendered):
        # fall back to the search-API card for the same listing.
        if value.isdigit():
            offer = self._find_offer_by_id(int(value))
            if offer is not None:
                offer["description"] = ""
                offer["seller"] = None
                return offer
        raise OlxError(
            f"could not extract listing data from {url} "
            "(page layout may have changed or the ad was removed)"
        )

    def _find_offer_by_id(self, offer_id: int) -> dict[str, Any] | None:
        try:
            result = self.search(str(offer_id), max_results=10)
        except (OlxError, RequestException):
            return None
        for listing in result.get("listings") or []:
            if listing.get("id") == offer_id:
                return listing
        return None

    def _listing_url(self, url_or_id: str | int) -> str:
        value = str(url_or_id).strip()
        if value.isdigit():
            return f"{BASE_URL}/d/anuncio/{value}.html"
        if value.startswith("http://") or value.startswith("https://"):
            return value
        # Accept a bare slug like "iphone-12-IDJJze5"
        return f"{BASE_URL}/d/anuncio/{quote(value)}.html"

    def _normalize_ad(self, ad: dict[str, Any], fallback_url: str) -> dict[str, Any]:
        price = ad.get("price") or {}
        regular = price.get("regularPrice") or {}
        location = ad.get("location") or {}
        location_str = ", ".join(
            part
            for part in (location.get("cityName"), location.get("regionName"))
            if part
        ) or None
        user = ad.get("user") or {}

        photos = []
        for photo in ad.get("photos") or []:
            if isinstance(photo, str):
                photos.append(photo)
            elif isinstance(photo, dict):
                link = photo.get("link") or photo.get("url")
                if link:
                    photos.append(link)

        return {
            "id": ad.get("id"),
            "url": ad.get("url") or fallback_url,
            "title": strip_html(ad.get("title"), 200),
            "price": {
                "display": price.get("displayValue"),
                "amount": regular.get("value"),
                "currency": regular.get("currencyCode"),
                "negotiable": regular.get("negotiable"),
            }
            if price
            else None,
            "condition": ad.get("itemCondition"),
            "description": strip_html(ad.get("description")),
            "location": location_str,
            "created_time": ad.get("createdTime"),
            "seller": {"id": user.get("id"), "name": user.get("name")} if user else None,
            "photo_count": len(photos),
            "photos": photos,
        }

    # ---------------------------------------------------------------- download

    def download_image(self, url: str, dest: Path) -> Path:
        """Download one image to *dest*, inferring the extension from Content-Type."""
        resp = self._client.get(url, timeout=DOWNLOAD_TIMEOUT)
        resp.raise_for_status()
        content_type = (resp.headers.get("content-type") or "").split(";")[0].strip()
        ext = _CONTENT_TYPE_EXT.get(content_type, ".jpg")
        final = dest.with_suffix(ext)
        final.write_bytes(resp.content)
        return final