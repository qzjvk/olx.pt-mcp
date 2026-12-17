"""End-to-end smoke test: drives the MCP server over stdio like a real client.

Run:  .venv/bin/python tests/smoke_test.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

PY = str(ROOT / ".venv" / "bin" / "python")
OUT_DIR = Path("/tmp/opencode/olx-mcp-test-images")


def data_text(result) -> str:
    for block in result.content:
        if getattr(block, "type", None) == "text":
            return block.text
    return ""


async def main() -> int:
    params = StdioServerParameters(command=PY, args=["-m", "olx_pt_mcp"], cwd=str(ROOT))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print("== initialize OK ==")

            tools = await session.list_tools()
            names = [t.name for t in tools.tools]
            print(f"tools: {names}")
            assert {"search_listings", "get_listing", "get_listing_images",
                    "download_listing_images"} <= set(names), "missing tools"

            # 1. search
            res = await session.call_tool(
                "search_listings", {"query": "iphone", "max_results": 3}
            )
            import json

            search = json.loads(data_text(res))
            assert "error" not in search, search
            assert search["returned"] > 0, "no listings returned"
            first = search["listings"][0]
            print(f"search OK: {search['returned']}/{search['total']} listings; "
                  f"first: {first['title']!r} price={first['price']} photos={first['photo_count']}")

            # 2. listing details by numeric id
            res = await session.call_tool("get_listing", {"url_or_id": str(first["id"])})
            listing = json.loads(data_text(res))
            assert "error" not in listing, listing
            print(f"get_listing OK: id={listing['id']} price={listing['price']} "
                  f"photos={listing['photo_count']} location={listing['location']}")
            assert listing["photo_count"] > 0, "listing has no photos"

            # 3. image urls (resized)
            res = await session.call_tool(
                "get_listing_images",
                {"url_or_id": str(listing["id"]), "max_images": 2, "size": "800x600"},
            )
            images = json.loads(data_text(res))
            assert "error" not in images, images
            assert images["image_count"] <= 2 and images["images"], images
            print(f"get_listing_images OK: {images['image_count']} urls, first={images['images'][0]}")

            # 4. download images to disk
            res = await session.call_tool(
                "download_listing_images",
                {"url_or_id": str(listing["id"]), "dest_dir": str(OUT_DIR),
                 "max_images": 2, "size": "800x600"},
            )
            dl = json.loads(data_text(res))
            assert "error" not in dl and dl["downloaded"] > 0, dl
            for f in dl["files"]:
                size = Path(f).stat().st_size
                assert size > 1000, f"file too small: {f} ({size}B)"
                print(f"downloaded OK: {f} ({size} bytes)")

    print("\nALL SMOKE TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))