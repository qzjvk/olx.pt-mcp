# olx.pt-mcp

An [MCP](https://modelcontextprotocol.io) (Model Context Protocol) server for
[OLX.pt](https://www.olx.pt) — the Portuguese classifieds site. Search
listings, read ad details, and **fetch or download listing images**.

Built on the official Python MCP SDK (`mcp` v2) and
[curl_cffi](https://github.com/lexutv/curl_cffi) (Chrome TLS impersonation —
OLX's CloudFront rejects plain `httpx`/`urllib` clients with `403`).

## Tools

| Tool | Description |
| --- | --- |
| `search_listings` | Search OLX.pt by keyword. Returns id, url, title, price, condition, location, thumbnail and photo URLs. Supports `max_results` (≤50), `category_id`, `sort_by` (e.g. `filter_time:desc`), `offset`. |
| `get_listing` | Full details of one listing (price, description, seller, photos…). Accepts a listing URL **or** numeric ad id. |
| `get_listing_images` | CDN image URLs for a listing, optionally resized via `size="WIDTHxHEIGHT"` (e.g. `1024x768`). |
| `download_listing_images` | Download a listing's images to a local directory; returns saved file paths. |

All tools return JSON objects; failures come back as `{"error": "..."}`.

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -e .
```

Run the server over stdio:

```sh
.venv/bin/python -m olx_pt_mcp
```

## Use with OpenCode

This repo ships an `opencode.json` that registers the server as `olx`
(adjust the absolute paths to your checkout):

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "olx": {
        "type": "local",
        "command": ["/absolute/path/to/olx.pt-mcp/.venv/bin/python", "-m", "olx_pt_mcp"],
        "cwd": "/absolute/path/to/olx.pt-mcp"
      }
    }
  }
}
```

OpenCode watches the config and starts the server automatically. Verify with
`opencode mcp list`, then ask the agent to *"search OLX for a used bike in
Porto and download the first ad's images"*.

Other MCP clients (Claude Desktop, etc.) can use the same command with the
stdio transport.

## Test

```sh
.venv/bin/python tests/smoke_test.py
```

The smoke test drives the server over real MCP stdio: initialize → list
tools → search → get listing → fetch image URLs → download images to disk.

## Notes

- Uses OLX.pt's unofficial web API (`/api/v1/offers/`) plus the ad object
  embedded in listing pages (`window.__PRERENDERED_STATE__`). Not an official
  API — endpoints/layout can change without notice.
- Numeric ad ids are resolved to canonical listing URLs via the search API,
  since OLX only server-renders ad details on full slug URLs.
- Images are served by `ireland.apollo.olxcdn.com`; the `;s=WxH` URL suffix
  requests a resized variant from the CDN.

## License

MIT