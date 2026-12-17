"""MCP server exposing OLX.pt search + image fetch/download tools over stdio."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from curl_cffi.requests.exceptions import RequestException
from mcp.server.mcpserver import MCPServer

from .client import (
    DEFAULT_TIMEOUT,
    MAX_PAGE_SIZE,
    OlxClient,
    OlxError,
    fill_template,
    parse_size,
    resize_cdn_url,
)

mcp = MCPServer(
    name="olx-pt",
    instructions=(
        "Tools for OLX.pt (Portuguese classifieds). Use search_listings to find "
        "ads, get_listing for full details, get_listing_images for image URLs, "
        "and download_listing_images to save images locally. Listing URLs and "
        "numeric IDs are accepted anywhere a listing reference is required."
    ),
)

_client = OlxClient(timeout=DEFAULT_TIMEOUT)


def _error(exc: Exception) -> dict[str, Any]:
    return {"error": f"{type(exc).__name__}: {exc}"}


def _resolve_size(size: str | None) -> tuple[int, int] | None:
    return parse_size(size)


@mcp.tool(description="Search OLX.pt listings by keyword.")
def search_listings(
    query: str,
    max_results: int = 20,
    category_id: int | None = None,
    sort_by: str | None = None,
    offset: int = 0,
) -> dict[str, Any]:
    """Search OLX.pt listings.

    Args:
        query: Search keywords, e.g. "iphone 12" or "bicicleta".
        max_results: Max listings to return (1-50).
        category_id: Optional OLX category id to restrict the search.
        sort_by: Optional sort, e.g. "filter_time:desc" (newest first) or
            "price:asc".
        offset: Pagination offset.

    Returns:
        {"total": int|null, "returned": int, "listings": [{id, url, title,
        price, condition, location, created_time, promoted, thumbnail,
        photo_count, photos}]}
    """
    try:
        return _client.search(
            query,
            max_results=max_results,
            category_id=category_id,
            sort_by=sort_by,
            offset=offset,
        )
    except (OlxError, RequestException) as exc:
        return _error(exc)


@mcp.tool(description="Get full details of one OLX.pt listing (price, description, photos...).")
def get_listing(url_or_id: str) -> dict[str, Any]:
    """Fetch one OLX.pt listing.

    Args:
        url_or_id: Listing URL (https://www.olx.pt/d/anuncio/...) or numeric ad id.

    Returns:
        {id, url, title, price, condition, description, location,
        created_time, seller, photo_count, photos:[image URLs]}
    """
    try:
        return _client.get_listing(url_or_id)
    except (OlxError, RequestException) as exc:
        return _error(exc)


@mcp.tool(
    description="Fetch the image URLs (CDN links) of an OLX.pt listing, optionally resized."
)
def get_listing_images(
    url_or_id: str,
    max_images: int = 0,
    size: str | None = None,
) -> dict[str, Any]:
    """Get image URLs for a listing without downloading them.

    Args:
        url_or_id: Listing URL or numeric ad id.
        max_images: Limit the number of images returned (0 = all).
        size: Optional "WIDTHxHEIGHT" (e.g. "1024x768") to request resized
            images from the OLX CDN.

    Returns:
        {id, url, title, image_count, images:[urls]}
    """
    try:
        listing = _client.get_listing(url_or_id)
        if "error" in listing:
            return listing
        target = parse_size(size)
        images = listing["photos"]
        if target:
            width, height = target
            images = [resize_cdn_url(u, width, height) for u in images]
        if max_images and max_images > 0:
            images = images[: max_images]
        return {
            "id": listing["id"],
            "url": listing["url"],
            "title": listing["title"],
            "image_count": len(images),
            "images": images,
        }
    except (OlxError, RequestException) as exc:
        return _error(exc)


@mcp.tool(
    description="Download a listing's images to a local directory and return the saved file paths."
)
def download_listing_images(
    url_or_id: str,
    dest_dir: str = ".",
    max_images: int = 0,
    size: str | None = None,
) -> dict[str, Any]:
    """Download listing images to disk.

    Args:
        url_or_id: Listing URL or numeric ad id.
        dest_dir: Directory to save images into (created if missing).
        max_images: Limit the number of images downloaded (0 = all).
        size: Optional "WIDTHxHEIGHT" to request resized images from the CDN.

    Returns:
        {id, url, title, dest_dir, files:[absolute paths], errors:[...]}
    """
    try:
        listing = _client.get_listing(url_or_id)
        if "error" in listing:
            return listing

        target = parse_size(size)
        urls = listing["photos"]
        if target:
            width, height = target
            urls = [resize_cdn_url(u, width, height) for u in urls]
        if max_images and max_images > 0:
            urls = urls[:max_images]

        directory = Path(dest_dir).expanduser().resolve()
        directory.mkdir(parents=True, exist_ok=True)

        files: list[str] = []
        errors: list[str] = []
        for index, url in enumerate(urls):
            dest = directory / f"olx_{listing['id']}_{index:02d}"
            try:
                saved = _client.download_image(url, dest)
                files.append(str(saved))
            except RequestException as exc:
                errors.append(f"{url}: {exc}")

        return {
            "id": listing["id"],
            "url": listing["url"],
            "title": listing["title"],
            "dest_dir": str(directory),
            "downloaded": len(files),
            "files": files,
            "errors": errors,
        }
    except (OlxError, RequestException) as exc:
        return _error(exc)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()