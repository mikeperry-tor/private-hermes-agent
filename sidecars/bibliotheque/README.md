# `bibliotheque` sidecar

Hybrid semantic and BM25 document search over SQLite using pinned
`dyiapanis/bibliotheque`, remote OpenAI-compatible embeddings, `anymd` PDF
extraction, `path_prefix` filtering, and optional `sqlite-vec` scoring,
listening on `<prefix>.84.3:8601`.

The serving container runs in read-only MCP mode (`BIBLIOTHEQUE_READ_ONLY=1`).
Do not install or enable the in-gateway `bibliotheque` Hermes plugin at the
same time; both expose the same tool names, and the plugin would maintain a
separate local index inside `hermes`.

## Quick start (recommended)

1. **Create `sidecars/bibliotheque/.env`** (`chmod 600`) and set your document
   directory, token, and embedding settings (`.env.example` includes presets
   for a local host embedding server, Teep embeddings on Docker Desktop, and
   built-in local EmbeddingGemma-2):

   ```sh
   cp sidecars/bibliotheque/.env.example sidecars/bibliotheque/.env
   chmod 600 sidecars/bibliotheque/.env
   ```

   ```env
   BIBLIOTHEQUE_DOCS_DIR=/path/to/documents
   BIBLIOTHEQUE_HTTP_TOKEN=<output of openssl rand -hex 32>
   ```

   By default (`BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES=60`), the sidecar runs an
   initial incremental index automatically on startup and repeats 60 minutes
   after each run finishes. Keeping this setting non-zero is recommended so the
   index stays synchronized across library changes and stack updates without
   manual reindex commands (setting `0` disables scheduled reindexing and
   requires manual `reindex` runs).

   On Linux hosts with private (`0600`/`0700`) document trees, see
   [Linux document-directory permissions](../README.md#linux-document-directory-permissions)
   (`bibliotheque` runs as UID `10006`).

2. **Allowlist port `8601`** in `config/network/mcp-allowlist.json` (adjusting
   `10.203` for `NETWORK_PREFIX`):

   ```json
   [
     {"ip": "10.203.84.3", "port": 8601}
   ]
   ```

3. **Grant the embedding endpoint in root `.env`** (skip when using built-in
   local EmbeddingGemma-2):

   - Host embedding server (for example, port `8081`):
     `SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS=8081`
   - Teep embeddings on Docker Desktop (default `TEEP_HOST_PORT=8337`):
     `SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS=8337`
   - LAN embedding server: use `SIDECAR_INTEGRATIONS_LAN_ENDPOINTS`.

4. **Enable the sidecar in root `.env` and start the stack:**

   ```env
   ENABLED_SIDECARS=bibliotheque
   ```

   ```sh
   make down && make up
   ```

   `make up` builds and starts every sidecar in `ENABLED_SIDECARS` and applies
   the updated allowlist and port grants. `make down` stops and removes managed
   sidecar containers while preserving persistent data.

5. **Register the MCP endpoint in Hermes** (via `hermes-config` or the WebApp
   MCP settings):

   - **URL:** `http://10.203.84.3:8601/mcp` (adjusting `10.203` for
     `NETWORK_PREFIX`)
   - **Header:** `Authorization: Bearer <BIBLIOTHEQUE_HTTP_TOKEN>`

## Configuration reference (`sidecars/bibliotheque/.env`)

- `BIBLIOTHEQUE_DOCS_DIR` (required): Absolute host path to the read-only
  document tree mounted at `/data/library`. It can share the same directory as
  `anymd`.
- `BIBLIOTHEQUE_HTTP_TOKEN` (required): Bearer token for HTTP MCP access
  (`openssl rand -hex 32`).
- `BIBLIOTHEQUE_EMBEDDING_BASE_URL`, `BIBLIOTHEQUE_EMBEDDING_MODEL`, and
  `BIBLIOTHEQUE_EMBEDDING_API_KEY`: OpenAI-compatible embedding endpoint
  (presets for local host `harrier-oss-v1-0.6b` and Docker Desktop Teep are in
  `.env.example`). Note that the embedding endpoint receives extracted document
  text, filenames, parent directory names, and search queries. To use
  `bibliotheque`'s built-in local EmbeddingGemma-2 (EG2) engine instead, leave
  `BIBLIOTHEQUE_EMBEDDING_BASE_URL` empty (or commented out) and rebuild (`make
  up` when enabled, or `./scripts/sidecars.py bibliotheque build`). Rebuilding
  with an empty URL installs upstream's CPU ONNX and PyTorch dependencies and
  bakes the pinned ~480 MB EG2 Q4 model into the image, enabling multimodal
  indexing (text, images, audio, and video) without an external embedding
  server. Local EG2 runs on CPU inside the container (slower than a host GPU
  server, especially in Docker VMs without GPU access). When switching from
  remote embeddings to local EG2, remove any unused
  `BIBLIOTHEQUE_EMBEDDING_API_KEY` from `sidecars/bibliotheque/.env` and any
  unused embedding-port grants from root `.env`. Reindexing detects the
  embedder stamp change and rebuilds automatically while keeping progress
  resumable if interrupted (searches using the new embedder remain unavailable
  until the rebuild publishes).
- `BIBLIOTHEQUE_QUERY_PREFIX` and `BIBLIOTHEQUE_DOC_PREFIX`: Optional asymmetric
  query and document prefixes (double-quote values containing `\n` so Compose
  preserves the newline).
- `BIBLIOTHEQUE_EMBEDDING_BATCH_SIZE` (default `32`) and
  `BIBLIOTHEQUE_EMBEDDING_TIMEOUT` (default `60` seconds): Lower the batch size
  (for example, `16`) and raise the timeout (for example, `300`) if the
  embedding server shares a local GPU with chat inference.
- `BIBLIOTHEQUE_VECTOR_BACKEND`: `sqlite-vec` (default, C/SIMD cosine) or
  `python`.
- `BIBLIOTHEQUE_OCR_MODE`: Optional OCR for scanned PDF pages: `off` (default)
  or `tesseract` (bundled CPU `tesseract-ocr` inside the container, which
  processes sparse pages with fewer than 24 visible alphanumeric characters).
  Raise `BIBLIOTHEQUE_PDF_TIMEOUT` (default `120` seconds) if indexing long
  scanned PDFs. After changing `BIBLIOTHEQUE_OCR_MODE`, run a
  [full rebuild](#reindexing-behavior-and-flags) to refresh previously indexed,
  unchanged PDFs. EPUB, DOCX, ODT, CSV, and RTF documents use upstream
  `firecrawl-anydoc` (their extracted text also goes to the embedding endpoint).
- `BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES`: Automatic background incremental
  reindexing interval inside the sidecar (default `60` minutes: runs
  incremental reindexing at container startup and 60 minutes after each run
  finishes). Keeping this non-zero is recommended so the index stays
  synchronized across library changes and stack updates; set `0` to disable
  (requiring manual `reindex` runs). Set `BIBLIOTHEQUE_REINDEX_ON_START=false`
  to skip the startup run.
- `BIBLIOTHEQUE_ALLOW_MCP_REINDEX`: Optional boolean (`false` by default). Set
  `true` to expose `bibliotheque_reindex` alongside `BIBLIOTHEQUE_READ_ONLY=1`
  so an agent (for example, after curating documents with `library-curator`)
  can trigger a single-flight background incremental reindex of `/data/library`
  or a validated `path_prefix` subdirectory. Subtree reindexing requires an
  existing index built with the same embedder, skips walking the rest of the
  library, and never discards an interrupted full-root stage. When enabled,
  `bibliotheque_status` reports `last_reindex` (including `scope`,
  `finished_utc`, `state`, and `summary`), and start, completion, and failure
  summaries log to container stderr.
- `BIBLIOTHEQUE_SKIP_FAILED_FILES`: Optional boolean (`false` by default). Set
  `true` to skip individual files that fail to read or time out during
  reindexing instead of aborting the whole index update. Incremental runs keep
  old entries for skipped files, while `--full`, `--replace`, and
  embedder-stamp-change rebuilds omit skipped files and drop their prior rows.
  Systemic errors (embedding failures, dimension mismatches, missing `anymd`,
  `anydoc`, or OCR dependency, disappearing roots, or empty output) still abort
  publication.

After editing `sidecars/bibliotheque/.env`, recreate the sidecar (`make down &&
make up`, or `down` then `up` via `./scripts/sidecars.py`).

## MCP tools

- `bibliotheque_search`: Hybrid semantic and BM25 search over indexed documents
  (and images, audio, and video when using local EG2), with optional
  `path_prefix` filtering. Returns matching URIs under `/data/library` (matching
  `anymd` when both mount the same host tree), snippets, scores, spans
  (character offsets into extracted text; seconds for `.srt`/`.vtt` subtitles,
  and for audio and video under local EG2; `-1` for filename or folder label
  matches), and image thumbnails under local EG2.
- `bibliotheque_browse`: Lists indexed directories (with recursive file counts)
  and files up to a requested depth with `limit` and `offset` pagination,
  returning `/data/library` paths (also accepts paths relative to
  `/data/library`).
- `bibliotheque_status`: Reports indexed row counts (`total` and `counts` by
  kind), distinct indexed file count (`uris`), active embedder, and indexed
  documents root (plus `last_reindex` when
  `BIBLIOTHEQUE_ALLOW_MCP_REINDEX=true`).
- `bibliotheque_reindex` (when `BIBLIOTHEQUE_ALLOW_MCP_REINDEX=true`): Starts a
  single-flight background incremental reindex of `/data/library` or an optional
  validated `path_prefix` subdirectory using `.reindex.lock`-serialized
  staging.

## Manual management and reindexing

Using `ENABLED_SIDECARS` in root `.env` is strongly recommended so `make up`
rebuilds `bibliotheque` together with `anymd` and `library-curator` and keeps
images, mounts, and indexed paths synchronized across updates. If you manage
`bibliotheque` manually instead, run `build` before `up` after stack updates so
the container picks up updated patches and mounts:

```sh
./scripts/sidecars.py bibliotheque build
./scripts/sidecars.py bibliotheque ls
./scripts/sidecars.py bibliotheque reindex /data/library
./scripts/sidecars.py bibliotheque up
./scripts/sidecars.py bibliotheque down
```

Use `./scripts/sidecars.py bibliotheque ls` to inspect `/data/library` inside a
fresh container with the same managed environment and mounts as `reindex`
(useful before running `--replace`, since running `--replace` against an empty
or unmounted directory clears the index).

### Reindexing behavior and flags

`reindex` builds updates in a staging SQLite database and publishes them
atomically via SQLite `backup()`, so live MCP searches continue uninterrupted
and failed runs leave the live store unchanged. If a run is interrupted or fails
mid-way (for example, on a transient embedding timeout), the next run resumes
from the staging database and skips already-embedded unchanged files as long as
the embedder stamp, source roots, and `--replace` mode match (passing `--full`,
changing roots or `--replace`, or running a scheduled reindex against a manual
stage with different options discards staging and starts fresh). Files or
subdirectories that vanish mid-walk (`ENOENT`) are skipped rather than aborting
the run.

- **Incremental by default:** When the stored embedder stamp matches your
  current model and prefixes, unchanged files are skipped, moved files reuse
  existing content rows without re-embedding, and renamed roots reuse them when
  the old root has no remaining live indexed files and verified matches are at
  least as numerous as missing files (incompatible extraction-mode renames,
  changed label rows, and renamed media basenames are re-embedded), new or
  modified files are embedded, and deleted, truncated, symlink-replaced, or
  relocated stale URIs are removed.
- **Full rebuild (`--full`):** Pass `--full` to force re-embedding every file
  (required after extraction-logic updates, changing `BIBLIOTHEQUE_OCR_MODE`, or
  if a provider changes embedding dimensions or weights behind the same model
  name):

  ```sh
  ./scripts/sidecars.py bibliotheque reindex --full /data/library
  ```

- **Clearing or changing roots (`--replace`):** Pass `--replace` if you
  intentionally want to clear a populated index or drop previously indexed
  roots.
- **Skipping per-file failures (`--skip-failed-files`):** Pass
  `--skip-failed-files` (or set `BIBLIOTHEQUE_SKIP_FAILED_FILES=true`) to
  publish updates when per-file `read_error` or `timeout` skips occur
  (preserving previously indexed rows on incremental runs, and omitting skipped
  files on `--full`, `--replace`, or stamp-change rebuilds).
- **Single-directory incremental refresh (`--subtree`):** Pass
  `--subtree /data/library/<subdir> /data/library` on an existing index with a
  matching embedder stamp to walk and reap only that subdirectory without
  touching the rest of the library or an interrupted full-root stage.

## Updating pinned `bibliotheque` and `anymd`

[Dockerfile](Dockerfile) pins an exact 40-character upstream
`BIBLIOTHEQUE_COMMIT` and a pinned `anymd` image digest because the six local
patches under `patches/` apply at build time and depend on `anymd`'s CLI flags.
To bump `bibliotheque`:

1. Fetch the target upstream commit SHA (for example,
   `git ls-remote https://github.com/dyiapanis/bibliotheque.git HEAD`). If also
   bumping the bundled `anymd` binary, inspect the multi-arch manifest digest
   with `docker buildx imagetools inspect ghcr.io/sylphxai/anymd:latest`.
2. In a scratch clone checked out at the new commit, verify all patches apply
   cleanly (`git apply --check sidecars/bibliotheque/patches/000*.patch`). If
   any patch conflicts or landed upstream, rebase or drop it (updating
   [Dockerfile](Dockerfile) and `tests/test_sidecars.py` if a patch is removed)
   and re-export with
   `git format-patch --no-signature -o /tmp/bib-patches <NEW_SHA>..HEAD`.
3. Update `ARG BIBLIOTHEQUE_COMMIT` (and the `anymd` digest, if changed) in
   [Dockerfile](Dockerfile) and the commit SHA noted in
   [docs/configuration.md](../../docs/configuration.md#tor-routed-sidecars).
4. Rebuild, run the patch unit tests inside the built image, and restart:

   ```sh
   ./scripts/sidecars.py bibliotheque build
   docker run --rm --entrypoint python3 private-hermes-bibliotheque:local \
     -m unittest tests/test_remote_reindex.py tests/test_anymd_pdf_extractor.py \
     tests/test_browse_and_readonly.py tests/test_sqlite_vec.py \
     tests/test_mcp_reindex.py tests/test_move_reuse.py
   ./scripts/sidecars.py bibliotheque down
   ./scripts/sidecars.py bibliotheque up
   ```

The `bibliotheque-data` named volume (`store.db`) is preserved across `down`
and `up` and included automatically in `make backup` and `make restore`.
