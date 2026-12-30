# `bibliotheque` sidecar

Hybrid semantic and BM25 document search over SQLite using pinned
`dyiapanis/bibliotheque`, remote OpenAI-compatible embeddings, `anymd` PDF
extraction, `path_prefix` filtering, and optional `sqlite-vec` scoring,
listening on `<prefix>.84.3:8601`.

The serving container runs in read-only MCP mode (`BIBLIOTHEQUE_READ_ONLY=1`),
exposing `bibliotheque_search`, `bibliotheque_browse`, and
`bibliotheque_status` (plus an optional zero-argument `bibliotheque_reindex`
trigger when `BIBLIOTHEQUE_ALLOW_MCP_REINDEX=true`). `bibliotheque_browse`
lists indexed directories (with recursive file counts) and files up to a
requested depth (with `limit` and `offset` pagination), returning absolute
paths under `/data/pdfs` that match `bibliotheque_search` and `anymd` when
`BIBLIOTHEQUE_DOCS_DIR` and `ANYMD_DOCS_DIR` point to the same host tree (these
tools also accept paths relative to `/data/pdfs`). Do not install or enable the
in-gateway `bibliotheque` Hermes plugin at the same time; both expose the same
tool names, and the plugin would maintain a separate local index inside
`hermes`.

## 1. Allowlist the MCP port and embedding endpoint

1. Add port `8601` to `config/network/mcp-allowlist.json` (adjusting `10.203`
   for `NETWORK_PREFIX`):

   ```json
   [
     {"ip": "10.203.84.3", "port": 8601}
   ]
   ```

2. If using a remote embedding server, grant its TCP port in root `.env` so
   `sidecar-egress-net` can reach it (skip this step when using built-in local
   EmbeddingGemma-2):
   - Host embedding server (for example, port `8081`):
     `SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS=8081`
   - Teep embeddings on Docker Desktop (default `TEEP_HOST_PORT=8337`):
     `SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS=8337`
   - LAN embedding server: use `SIDECAR_INTEGRATIONS_LAN_ENDPOINTS`.
3. Recreate the stack (`make down && make up`) so the firewall applies the
   updated allowlist and grants.

## 2. Configure `sidecars/bibliotheque/.env`

```sh
cp sidecars/bibliotheque/.env.example sidecars/bibliotheque/.env
chmod 600 sidecars/bibliotheque/.env
```

Key settings in `sidecars/bibliotheque/.env`:

- `BIBLIOTHEQUE_DOCS_DIR`: Absolute host path to the read-only document tree
  mounted at `/data/pdfs`. It can share the same directory as `anymd`.
- `BIBLIOTHEQUE_HTTP_TOKEN`: Required bearer token for HTTP MCP access
  (`openssl rand -hex 32`).
- `BIBLIOTHEQUE_EMBEDDING_BASE_URL`, `BIBLIOTHEQUE_EMBEDDING_MODEL`, and
  `BIBLIOTHEQUE_EMBEDDING_API_KEY`: OpenAI-compatible embedding endpoint
  (presets for local host `harrier-oss-v1-0.6b` and Docker Desktop Teep are in
  `.env.example`). Note that the embedding endpoint receives extracted document
  text, filenames, parent directory names, and search queries. To use
  `bibliotheque`'s built-in local EmbeddingGemma-2 (EG2) engine instead, leave
  `BIBLIOTHEQUE_EMBEDDING_BASE_URL` empty (or commented out) and rebuild the
  image (`./scripts/sidecars.py bibliotheque build`, or `make up` when enabled).
  Rebuilding with an empty URL installs upstream's CPU ONNX and PyTorch
  dependencies and bakes the pinned ~480 MB EG2 Q4 model into the image,
  enabling multimodal indexing (text, images, audio, and video) without an
  external embedding server. Local EG2 runs on CPU inside the container (slower
  than a host GPU server, especially in Docker VMs without GPU access). When
  switching from remote embeddings to local EG2, remove any unused
  `BIBLIOTHEQUE_EMBEDDING_API_KEY` from `sidecars/bibliotheque/.env` and any
  unused embedding-port grants from `SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS` or
  `SIDECAR_INTEGRATIONS_LAN_ENDPOINTS` in root `.env`. After switching between
  remote and local EG2 embeddings, run ordinary
  `./scripts/sidecars.py bibliotheque reindex /data/pdfs`: `reindex` detects the
  embedder stamp change and performs a full rebuild automatically while keeping
  progress resumable if interrupted (searches using the new embedder remain
  unavailable until the rebuild publishes).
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
  scanned PDFs. After changing `BIBLIOTHEQUE_OCR_MODE`, run
  [`reindex --full`](#reindexing-behavior-and-flags) to refresh previously
  indexed, unchanged PDFs. EPUB, DOCX, ODT, CSV, and RTF documents use upstream
  `firecrawl-anydoc` (their extracted text also goes to the embedding endpoint).
- `BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES`: Optional automatic background
  incremental reindexing inside the sidecar (`0` disables it; set for example
  `60` to run incremental reindexing at container startup and 60 minutes after
  each run finishes). Set `BIBLIOTHEQUE_REINDEX_ON_START=false` to skip the
  startup run.
- `BIBLIOTHEQUE_ALLOW_MCP_REINDEX`: Optional boolean (`false` by default). Set
  `true` to expose a zero-argument `bibliotheque_reindex` MCP tool alongside
  `BIBLIOTHEQUE_READ_ONLY=1` so an agent (for example, after curating documents
  with `library-curator`) can trigger a single-flight background incremental
  reindex of `/data/pdfs` using the same `.reindex.lock`-serialized staged
  pipeline. When enabled, `bibliotheque_status` also reports `last_reindex`.

On Linux hosts with private (`0600`/`0700`) document trees, see
[Linux document-directory permissions](../README.md#linux-document-directory-permissions)
(`bibliotheque` runs as UID `10006`).

After editing `sidecars/bibliotheque/.env`, recreate the sidecar (`down` then
`up`).

## 3. Build, index, and start

```sh
./scripts/sidecars.py bibliotheque build
./scripts/sidecars.py bibliotheque reindex /data/pdfs
./scripts/sidecars.py bibliotheque up
```

Or add `bibliotheque` to `ENABLED_SIDECARS` in root `.env` so `make up` builds
and starts it automatically (if `BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES` is
non-zero, the container also runs an initial incremental reindex in the
background on startup while serving MCP immediately).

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
  current model and prefixes, unchanged files are skipped, new or modified
  files are embedded, and deleted, truncated, or symlink-replaced files are
  removed.
- **Full rebuild (`--full`):** Pass `--full` to force re-embedding every file
  (required after extraction-logic updates or if a provider changes embedding
  dimensions or weights behind the same model name):

  ```sh
  ./scripts/sidecars.py bibliotheque reindex --full /data/pdfs
  ```

- **Clearing or changing roots (`--replace`):** Pass `--replace` if you
  intentionally want to clear a populated index or drop previously indexed
  roots.

## 4. Register the MCP endpoint in Hermes

In `hermes-config` or the WebApp MCP settings, add an HTTP MCP server:

- **URL:** `http://10.203.84.3:8601/mcp` (adjusting `10.203` for
  `NETWORK_PREFIX`)
- **Header:** `Authorization: Bearer <BIBLIOTHEQUE_HTTP_TOKEN>`

## Updating pinned `bibliotheque` and `anymd`

[Dockerfile](Dockerfile) pins an exact 40-character upstream
`BIBLIOTHEQUE_COMMIT` and a pinned `anymd` image digest because the five local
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
     tests/test_mcp_reindex.py
   ./scripts/sidecars.py bibliotheque down
   ./scripts/sidecars.py bibliotheque up
   ```

The `bibliotheque-data` named volume (`store.db`) is preserved across `down`
and `up` and included automatically in `make backup` and `make restore`.

`make down` stops and removes this container automatically. To stop only
`bibliotheque`:

```sh
./scripts/sidecars.py bibliotheque down
```
