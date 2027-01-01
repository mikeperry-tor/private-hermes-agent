---
name: library-curator
description: "Curate /data/library via library-curator, drop, and reindex."
version: 1.0.0
author: Private Hermes
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [library-curator, pdf, documents, rag, mcp, anymd, bibliotheque]
    category: research
    requires_toolsets: [mcp-library-curator]
---

# `library-curator` Workflow and Limits

Use this guidance whenever calling the `library-curator` MCP server in Private
Hermes. This skill overrides upstream MCP instructions on conflict.

## Adding documents and notes

- When configured inside `bibliotheque` and `anymd`'s document library, all
  `library-curator` tools use the same `/data/library/...` path namespace as
  `bibliotheque_browse`, `bibliotheque_search`, and `anymd`. Call
  `curator_status` if you need to check `writable_root` (for example
  `/data/library` for whole-library curation or `/data/library/hermes_curated`
  for a dedicated subdirectory). Every path argument (`dst`, `src`,
  `path_prefix`) must start with `writable_root` (or the matching subpath
  relative to `/data/library`, such as `/data/library/hermes_curated/notes/a.md`
  or `hermes_curated/notes/a.md`); bare paths like `notes/a.md` or
  `/data/library/notes/a.md` are rejected when `writable_root` is a
  subdirectory.
- **Public HTTP(S) URLs:** Use `curator_fetch_url(url, dst)` to capture public
  PDFs and documents into the library (use `anymd` `read` instead for small
  ephemeral reads that complete within 30 seconds). `curator_fetch_url` routes
  through Tor using a socket inactivity timeout rather than `anymd`'s fixed
  30-second total deadline and rejects private, loopback, or local addresses.
- **Notes and summaries:** Use `curator_store_text(dst, content)` for UTF-8
  Markdown or text notes. Prefer `.md` or `.txt` extensions so `bibliotheque`
  indexes them.
- **Executor-downloaded or generated binary files:** For login-gated,
  JS-rendered, or locally compiled PDFs, write the completed file into
  `/mnt/library-drop/<path>` using `terminal` or `execute_code` (note that
  `/mnt/library-drop` is outside Hermes's SSH `write_file` roots), then call
  `curator_promote(drop_path, dst)`.
- **Limits and extension scope:** Defaults are `250 MiB` per file and `10 MiB`
  for inline text (`curator_store_text` and `curator_replace` with `content`;
  check `curator_status` for active values). By default, `allowed_extensions`
  covers the union of `bibliotheque`'s indexable document set (including PDF,
  EPUB, DOCX, ODT, CSV, and RTF; plus media when enabled) and `anymd`'s
  searchable document formats (`.pptx`, `.xlsx`, `.xls`, `.xlsm`, `.ods`,
  `.tsv`, `.xhtml`, and `.markdown`, which `anymd` reads and searches and
  `bibliotheque` skips without error). `text_extensions` is only the UTF-8
  inline-text subset for `curator_store_text` and `curator_replace`, not
  `bibliotheque`'s index limit.
- Missing parent subdirectories under `dst` are created automatically by
  `curator_fetch_url`, `curator_store_text`, `curator_promote`, and
  `curator_move`.

## Inspecting, resolving conflicts, and reorganizing

- Use `curator_list` to browse existing folders and files (metadata-only by
  default; pass `include_sha256=true` only when a hash is needed).
- Create tools reject conflicts rather than overwriting existing files with
  different content. To update an existing file when reorganization is enabled,
  pass its current SHA-256 to `curator_replace(dst, expected_sha256, ...)`; the
  previous version is archived to `.trash/`.
- Use `curator_move(src, dst)` to rename or move files and directories, and
  `curator_archive(src)` to soft-delete files or directories into `.trash/`.

## Reading and searching curated files

- Tool responses return `path` in the shared `/data/library/...` namespace (when
  mapped into the library), matching `bibliotheque` and `anymd` directly. Pass
  that `path` straight to `anymd` to read newly promoted or fetched files
  immediately without waiting for `bibliotheque_reindex`. If
  `bibliotheque_search` misses a newly curated file before reindexing finishes,
  fall back to `anymd` `search`.
- If `bibliotheque_reindex` is available on the `bibliotheque` MCP server, call
  it after curating, moving, or archiving files so `bibliotheque_search` and
  `bibliotheque_browse` reflect the updated library.
- To avoid walking the entire library (which can take many minutes on large or
  cloud-backed corpora and can hit unrelated library errors), call
  `curator_status` to read `writable_root` and pass that path as `path_prefix`
  to `bibliotheque_reindex` whenever `writable_root` is a subdirectory under
  `/data/library` (for example `path_prefix="/data/library/hermes_curated"`).
  Subtree reindexing requires an existing index built with the same embedder;
  if it fails because no matching index exists yet or existing URIs sit outside
  the supplied root, retry once without `path_prefix`. For adding or updating
  files in one folder, you may pass the parent directory of the returned `path`;
  after a cross-directory `curator_move` or removing a folder, pass
  `writable_root` (or omit
  `path_prefix`) so old paths are reaped.
- While a reindex runs, poll `bibliotheque_status` until
  `last_reindex.finished_utc` is set (index row counts update only when the run
  publishes), then check `last_reindex.state` (`"succeeded"` or `"failed"`) and
  `last_reindex.summary`. `last_reindex` is `null` until an MCP-triggered
  reindex runs in the current container lifetime; it does not mean the index
  is empty or stale.
- If `bibliotheque_reindex` returns `already_running`, it does not queue a
  follow-up scan. When `source` is `"mcp"`, poll `bibliotheque_status` until
  `last_reindex.finished_utc` is set, then call `bibliotheque_reindex` once
  more. When `source` is `"external"`, retry `bibliotheque_reindex` after a
  short delay until it returns `"started"` (`bibliotheque_status` tracks only
  MCP-triggered jobs).
- `bibliotheque` skips notes with fewer than 50 characters of extracted text
  and refuses to clear the index automatically when the last indexed document
  is removed (ask the operator to run a manual `reindex --replace` if clearing
  an emptied library).
