# HANDOFF — cloud deployment prep + text-tagger service-import migration (2026-12-16)

> Status: text-tagger service-import migration and ranker local port/Dockerfile
> cleanup implemented and tested on 2026-12-16. Remaining release/deployment
> files are uncommitted. Do not commit or push unless the human explicitly asks.

## Context

- This file is the working handoff. There is no `plan.md`; use this file.
- `GENERAL-PLAN.md` has been augmented with §66 (ranker cloud/local port and
  release prep) and §67 (text-tagger service import on public `8080`).
- Prior §60/§64 work is complete and was runtime-verified on Windows on
  2026-12-14.
- Latest suites after the 2026-12-16 migration: corpus `287 tests, OK`;
  text-tagger `123 tests, OK`.
- The text-tagger service-import migration is implemented: one public `8080`
  port, API-key import routes, and a global cooldown limiter. `/health` is a
  basic unauthenticated status endpoint and is outside the limiter. The ranker
  local port/Dockerfile cleanup is implemented: container `8080`, host
  `8081:8080`, `.env`-sourced `LABEL_STUDIO_URL`, and `RANKER_PORT` default
  `8080`. Remaining work is deployment/runtime verification and key/image
  rotation.

## Completed baseline (do not redo)

- §64 local Docker orchestration:
  - `RUN.bat` is the primary local entry point in both repositories.
  - Machine-specific copies live in ignored `pre_run.local.bat` files; tracked
    samples are `pre_run.bat.template`.
  - Local RUN uses independent containers and `host.docker.internal`.
- §60 hardening:
  - ranker project-name validation plus Flask 400 handling;
  - `shell=True` removed from KenLM `lmplz` calls;
  - SQL audit completed; data-bearing SQL uses placeholders;
  - dispatch-status regression test added.
- `RANKER_SERVER_URL` and `LABEL_STUDIO_URL` are required at startup with no
  code fallback.
- Latest suites: corpus `287 tests, OK`; text-tagger `123 tests, OK`.
- Docker runtime was verified on Windows on 2026-12-14.

## Repositories and working-tree state

### `corpus_foundation`

Branch: `master`. Do not commit or push without an explicit request.

Uncommitted WIP:

- `ranker_server/ranker_server_files/Dockerfile.ranker`
  - Uses `ENV RANKER_PORT=${RANKER_PORT}` and `EXPOSE 8080`.
  - Keeps `LABEL_STUDIO_URL` and `LABEL_STUDIO_API_KEY` `ENV` lines as
    documentation for now; Cloud Run must still supply runtime values.
  - Makes `RANKER_PROJECTS_DIR`, `RANKER_TOKENIZER`, and
    `RANKER_DEBUG_WORD_PERPLEXITY` configurable via `ARG` defaults.
- `ranker_server/ranker_server_files/.env.template`
  - Contains `RANKER_PORT=8080` and `LABEL_STUDIO_URL` on text-tagger `8080`.
  - `.env` is local-dev only; Cloud Run uses runtime env vars and Secret Manager.
- `ranker_server/ranker_server_files/config.py`
  - Reads `RANKER_PORT`; defaults to `8080` when missing or empty.
- `ranker_server/build_utils/RUN.bat`
  - Maps host `8081` to container `8080`; reads `LABEL_STUDIO_URL` from `.env`
    and no longer sets an `-e LABEL_STUDIO_URL` override.
- `ranker_server/ranker_server_files/Docker-compose.ranker`
  - Exposes container `8080` only; the local RUN path is the host-mapping
    exception (`8081:8080`).
- `ranker_server/build_utils/release.bat`
  - Builds, tags, configures Artifact Registry auth, and pushes.
  - Reads Docker Hub/Artifact Registry coordinates from ignored
    `release.pre_run.bat`; tracked `release.pre_run.bat.template` contains
    placeholders only.
  - Preserve repo CRLF conventions when editing.

Other current-state facts:

- The ignored local ranker `.env` contains `RANKER_PORT=8080`; do not print its
  secret values.
- Text-tagger reaches the ranker at `http://host.docker.internal:8081`; the
  ranker reaches text-tagger at `http://host.docker.internal:8080`.
- `ranker_server/.dockerignore` was added and excludes `.env`,
  `release.pre_run.bat`, caches, and `tests/.test-deps`. Existing pushed images
  may still contain the old local service key; rotate it and replace/delete old
  image tags.

### `text-tagger`

Branch: `master`. Do not commit or push without an explicit request.

Uncommitted WIP:

- `Dockerfile` keeps `ENV BACKLOG_DB=${BACKLOG_DB}` and
  `ENV AUTH_DB=${AUTH_DB}` as documentation for now; `EXPOSE` is `8080` only.
- `server.py`, `auth.py`, `test_server.py`, `test_auth.py`, `.env.template`,
  `docker-compose.yml`, `RUN.bat`, and `README.md` contain the migration changes.
- `release.bat` reads release coordinates from ignored `release.pre_run.bat`;
  tracked `release.pre_run.bat.template` contains placeholders only.

Current implementation facts:

- One public HTTP server runs on `8080`; the second `8081` server is gone.
- `GET /health` is unauthenticated on `8080`, returns only `{"status":"ok"}`,
  and is not subject to the cooldown limiter.
- Service import paths are `POST /api/projects/<id>/import` and
  `POST /api/projects/<id>/tasks`, using
  `Authorization: Token <TEXT_TAGGER_SERVICE_API_KEY>`.
- The service key is rejected on all normal UI/API routes.
- `CooldownLimiter` is a separate global process-wide limiter in `auth.py`:
  2 requests per rolling 20 seconds, then a 60-second cooldown with `429` and
  `Retry-After`. It applies only to the service-import routes, never `/health`.
- The limiter runs before API-key validation; invalid attempts count.
- `TEXT_TAGGER_INTERNAL_PORT` and all `8081` references are removed.
- `RUN.bat`, `docker-compose.yml`, and the Dockerfile publish/expose only `8080`.
- text-tagger has its own `.dockerignore` that already excludes `.env`.

## Non-negotiable constraints

- Cloud Run target; this service will run with **one instance only**
  (`max-instances=1`).
- Both web services listen on container `8080`; text-tagger publishes host
  `8080:8080`, ranker publishes host `8081:8080`. Keep `EXPOSE 8080` static in
  both Dockerfiles.
- Keep `ENV RANKER_PORT=${RANKER_PORT}` in `Dockerfile.ranker`; `config.py` reads
  `RANKER_PORT` and defaults to `8080` when missing or empty.
- Keep Dockerfile documentation `ENV` lines for `LABEL_STUDIO_URL`,
  `LABEL_STUDIO_API_KEY`, `BACKLOG_DB`, and `AUTH_DB` for now. They do not load
  `.env`; Cloud Run must supply runtime values and secrets.
- `.env` is local-dev only. Cloud Run has no `.env`.
- `RANKER_PROJECTS_DIR`, `RANKER_TOKENIZER`, and
  `RANKER_DEBUG_WORD_PERPLEXITY` are configurable via `ARG` defaults
  (`/workspace/ranker_projects`, `SPM`, `true`).
- `/health` stays simple, public, non-sensitive, and outside the limiter.
- `release.bat` keeps its current build/tag/configure/push flow, with coordinates
  supplied by ignored `release.pre_run.bat`.
- Do not add a `gcloud run deploy` step unless the user explicitly asks.
- No database schema changes. §65 remains planned and unapproved.
- No `logger.warning`; use `logger.error` or `logger.info`.
- Corpus Markdown/batch files use CRLF; Python/YAML/env files use LF.
- Do not expose secrets in logs, docs, commits, or test output.

## Implemented in this pass (2026-12-16)

### A. Move text-tagger service import to public `8080`

Files: `/workspace/text-tagger/server.py`, `auth.py`, tests, docs.

1. Remove the separate internal server:
   - remove `INTERNAL_PORT`, `InternalHandler`, `--internal-port`, and the
     second `ThreadingHTTPServer`;
   - remove `TEXT_TAGGER_INTERNAL_PORT` from `.env`, `.env.template`, and docs.
2. Add unauthenticated `GET /health` on public `8080` returning only
   `{"status":"ok"}`, outside the cooldown limiter.
3. Allow service-key POSTs on public `8080` only for:
   - `/api/projects/<id>/import`
   - `/api/projects/<id>/tasks`
4. In the public handler authorization:
   - detect service-import paths before JWT validation;
   - check the cooldown limiter first;
   - then check `service_auth_ok()`;
   - never let the service key authorize any other route.
5. In public `do_POST`, handle service-import paths immediately after body
   size/JSON parsing, before the normal dictionary-only validation, so list
   payloads work.
6. Keep the existing `Authorization: Token ...` header format so the ranker SDK
   does not need an auth-protocol change.

### B. Add global in-memory cooldown limiter

Add `CooldownLimiter(limit=2, window_seconds=20, cooldown_seconds=60)` for
service-import routes only; never apply it to `/health`.

Required semantics:

- One global bucket for the whole process, not per IP.
- Track recent access timestamps.
- On each access:
  1. If `now < cooldown_until`, reject.
  2. Prune timestamps older than `now - 20` seconds.
  3. If two timestamps remain in the window, the new request is the 3rd:
     - reject with `429`;
     - set `cooldown_until = now + 60`;
     - clear recent timestamps.
  4. Otherwise append `now` and allow.
- During cooldown, do not update timestamps.
- After cooldown, the window starts fresh.
- No background thread or timer; pruning is passive on access.
- Use a lock because the HTTP server is threaded.
- Use `time.monotonic()` and an injectable clock for tests.
- Return `Retry-After` with the remaining cooldown seconds.
- The 3rd request is assumed to be rejected and starts the cooldown. If the
  user later wants the 3rd accepted, adjust this before implementation.

Accepted tradeoff: a botnet can exhaust the global bucket and temporarily block
the legitimate ranker until cooldown expires.

### C. Update ranker integration for text-tagger `8080`

- Changed `LABEL_STUDIO_URL` from text-tagger `8081` to `8080`:
  - local: `http://host.docker.internal:8080`
  - compose/cloud: the text-tagger service URL on `8080`
- Updated ranker tests from `http://text-tagger.test:8081`.
- Kept `LABEL_STUDIO_API_KEY` as the shared service key.
- Ranker release/port work was completed separately; see §66.

### D. Remove text-tagger `8081` deployment surface

- `Dockerfile`: `EXPOSE 8080` only.
- `docker-compose.yml`: remove `8081:8081`; healthcheck on
  `http://127.0.0.1:8080/health`.
- `RUN.bat`: remove `-p 8081:8081`.
- README and GENERAL-PLAN §20.5/§67 references updated.

### E. Tests

Update `test_server.py` and `test_auth.py`:

- use only the public base URL for service import;
- send `Authorization: Token ...` on public import requests;
- remove internal-server setup;
- assert no API key -> `401`;
- assert valid key -> `201`;
- assert 3rd request within 20 seconds -> `429` with `Retry-After`;
- assert cooldown blocks until 60 seconds pass;
- assert request after cooldown passes;
- assert sliding-window expiration allows a request after 20 seconds;
- assert service key is rejected on normal UI endpoints;
- assert public `/health` works without auth.

Unit-test the limiter with a mocked clock; do not use real sleeps.

### F. Security follow-up

- Added `ranker_server/.dockerignore` excluding:
  - `**/.env`
  - `**/.env.*` except `**/.env.template`
  - `build_utils/release.env`
  - `**/__pycache__`
  - `**/*.pyc`
  - `tests/.test-deps`
- Kept `deps/labelstudio_import.json` available to the image.
- Still pending: rotate the old service/API key and replace/delete old pushed
  image tags.
- Moved ranker release coordinates into ignored `release.pre_run.bat` with a
  tracked placeholder-only `release.pre_run.bat.template`.

## Verification

Run from the relevant repository:

```bash
cd /workspace/corpus_foundation_2/corpus_foundation/ranker_server
python3 -B -m unittest discover -s tests -p 'test_*.py'

cd /workspace/text-tagger
python3 -B -m unittest discover -p 'test_*.py'
```

Also run `py_compile`, `git diff --check`, compose YAML parsing, and a targeted
search for stale `TEXT_TAGGER_INTERNAL_PORT`, text-tagger internal `8081`
deployment references, and old ranker `9090` references.

Results on 2026-12-16:
- corpus suite: `287 tests, OK`.
- text-tagger suite: `123 tests, OK`.
- `py_compile` passed in both repositories.
- Both compose files parse as valid YAML.
- No stale `TEXT_TAGGER_INTERNAL_PORT` or text-tagger-internal `8081`
  deployment references remain; `8081` now appears only as the ranker host URL.
- No `9090` remains in current server/config/docs; only historical research
  CSV values contain that digit sequence.

Docker is unavailable in this environment; container startup and Cloud Run
routing checks remain Windows/cloud checks.

## Deployment rollout remaining

1. [done locally] Add the `8080` service-import route to text-tagger.
2. [done locally] Update ranker `LABEL_STUDIO_URL` to text-tagger `8080`.
3. [done locally] Remove text-tagger `8081` publishing/process.
4. [done locally] Align ranker on container `8080`: RUN maps host `8081:8080`,
   compose exposes `8080` only, `EXPOSE 8080`, and `RANKER_PORT` default `8080`.
5. Rebuild, re-push, rotate the old key, and replace/delete old image tags.

## Remaining / deferred

- Cloud Run deployment and runtime verification remain.
- Track `release.pre_run.bat.template` and verify no secret values are committed.
- Cloud Run mount strategy for `ranker_projects` is managed by the user.
- §65 offline review persistence remains planned and unapproved.
