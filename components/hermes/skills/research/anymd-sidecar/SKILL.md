---
name: anymd-sidecar
description: "Read, search, OCR /data/pdfs & URLs to Markdown (anymd)."
version: 1.0.0
author: Private Hermes
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [anymd, pdf, documents, rag, mcp, tor]
    category: research
    requires_toolsets: [mcp-anymd]
---

# `anymd` Sidecar Limits and Workflow

Use this guidance whenever calling the `anymd` MCP server in Private Hermes.

## Search, citation, and tool routing

- Use the `pdf` skill for programmatic PDF creation, merging, form filling, or
  editing; use `anymd` to read, convert to Markdown, search, OCR, or inspect
  documents under `/data/pdfs` and quick public URLs.
- Use `bibliotheque_search` for semantic discovery across the indexed library,
  `anymd` for exact search, full reads, and page or node locators under
  `/data/pdfs`, and executor tools for code or `/workspace` files.
- `bibliotheque` snippets come from extracted or OCR text and may contain
  artifacts; pass a distinctive snippet phrase to `anymd` search on the
  returned URI for exact page and node locators, and read the page before
  quoting verbatim.
- Ignore `anymd Pro` pricing and Pro-only operations (`cite_check`,
  `video_timeline`, `render_frame`) mentioned in upstream tool descriptions:
  Private Hermes runs the open-source `anymd` build. Verify verbatim quotes
  directly against the page returned by `anymd` `read` after locating it with
  `anymd` `search`. When `anymd` `read` reports `title: Unknown`, fall back to
  metadata in the filename (such as `title -- author -- year -- publisher`).

## Beyond `read` and `search` (`inspect`)

For PDFs under `/data/pdfs` when Markdown is not enough, `anymd` `inspect`
supports:

- `inspect`: Page count, metadata, and per-page facts.
- `render_page`: Render pages to PNG images.
- `extract_regions`: Crop bounding boxes out of rendered pages.
- `ocr_pages` / `analyze_regions`: Run configured OCR or vision extraction on
  selected pages or regions.
- `structure`: Structured JSON document map, elements, and geometry (`profile`
  `quality` or `research` adds trust and accessibility reports).
- `compare`: Page-level text diff between two PDFs (`sources[0]` vs
  `sources[1]`).

## Filesystem scope (`/data/pdfs` only)

- `anymd` runs in a separate sidecar container with read-only access only to the
  operator's host document tree mounted at `/data/pdfs` (its working directory).
- `anymd` cannot see files in the SSH executor (`/workspace`, `/home/runner`, or
  mounted project directories).
- Do not search `anymd` for files downloaded into the SSH executor or pass
  executor paths to `anymd`.

## Remote URL fetches (30-second Tor timeout)

- `anymd` routes outbound `http(s)://` fetches through Tor and enforces a fixed
  30-second total deadline covering DNS resolution, TLS handshakes, redirects,
  and downloading the full response body.
- Small, fast public documents may succeed over Tor, but larger or slower remote
  PDFs frequently time out.
- For ephemeral reads of small public URLs, use `anymd` `read`; to save a URL
  into the library (or for larger, slower downloads that exceed 30 seconds),
  use `library-curator` `curated_fetch_url` when attached.
- `anymd` rejects private and loopback IP addresses by default; do not use it to
  fetch local or LAN URLs.

## Fallback for remote or executor-local PDFs

When an `anymd` remote URL fetch times out, or when you already have a PDF in
the SSH executor:

1. Download the file inside the SSH executor (for example with `curl` into
   `/workspace`) if it is not already there.
2. Extract text or inspect the PDF directly inside the SSH executor (for example
   with Python PDF libraries or shell utilities) instead of retrying `anymd` on
   the executor path.
3. Reserve `anymd` for reading and searching documents already present under
   `/data/pdfs` and small public URLs that complete within 30 seconds.
4. If the `library-curator` MCP server is also attached, use
   `curated_fetch_url` or stage the file in `/mnt/library-drop` and call
   `curated_promote`, then pass the returned `/data/pdfs/...` path to `anymd`.
