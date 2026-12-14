# HANDOFF — local Docker orchestration + §60 hardening (2026-12-13)

> Status: implemented locally; static verification passed. Docker runtime was
> verified on a Windows host on 2026-12-14.
> Do not commit or push unless the human explicitly asks.

## Context

- The prior §61 buffered-mode removal and strict-lorem auto-bootstrap work is
  complete and committed locally (`a1e9cac`, `747037f`).
- The next task is the user's local-development Docker cleanup plus §60
  security hardening.
- The compose/deployment path keeps the ranker internal. The local RUN path
  publishes text-tagger `8080`/`8081` and ranker `9090` as documented below.

## Goal

- Make `RUN.bat` the primary local-development entry point in each repository.
- Keep both compose files as deployment references that match the `RUN.bat`
  topology.
- RUN path publishes text-tagger `8080`/`8081` and ranker `9090`.
- Keep machine-specific setup in ignored `pre_run.local.bat`; keep a
  `pre_run.bat.template` sample tracked.
- Apply defense-in-depth fixes in the ranker for §60.

## Key decisions

- RUN path uses independent containers; no shared Compose network required.
- Containers: `text-tagger`, `gagauz-ranker`.
- Volumes: `text-tagger-data`, `ranker_projects`.
- text-tagger -> `http://host.docker.internal:9090`.
- ranker -> `http://host.docker.internal:8081`; Label Studio, when enabled, ->
  `http://label-studio:8080`.
- RUN path publishes text-tagger `8080`/`8081` and ranker `9090`.
- Corpus `RUN.bat` calls optional `pre_run.local.bat` before the original
  build/run flow.
- text-tagger `RUN.bat` removes/recreates its container, builds, and starts it
  with the host-side ranker URL.
- Label Studio remains supported but is a commented block in
  `text-tagger/docker-compose.yml`, because it shares host port `8080` with the
  built-in UI.
- `.env` remains the local config source; `.env.template` stays tracked.
- No `/setup` retry loop. Ranker startup remains best-effort and must not make
  text-tagger fail.
- `/debug/<project_id>` stays unchanged and internal-only. It is a diagnostic
  aid for Label Studio SDK/task operations, not a public endpoint.
- `shell=True` in KenLM training was only used for stdin/stdout redirection; it
  was replaced with an argument list and explicit file handles.

## Changes

### Batch entry points

- Renamed `ranker_server/build_utils/build_run_ranker_srv.bat` to
  `ranker_server/build_utils/RUN.bat`.
- Renamed `initial_etl_raw_corpus/build_utils/build.bat` to
  `initial_etl_raw_corpus/build_utils/RUN.bat`.
- `ranker_server/build_utils/RUN.bat`: keeps the export/build flow, then starts
  a plain `gagauz-ranker` container with `-p 9090:9090`; the machine-specific
  `docker cp` block now belongs in `pre_run.local.bat` (sample:
  `pre_run.bat.template`).
- `initial_etl_raw_corpus/build_utils/RUN.bat`: kept the original build/run/copy
  flow; the machine-specific copy/robocopy/Remove-Item block now belongs in
  `pre_run.local.bat` (sample: `pre_run.bat.template`).
- Rewrote `text-tagger/RUN.bat`:
  - clean old `text-tagger` / `text-tagger-container`;
  - build;
  - run as `text-tagger`, publishing `8080` and `8081`;
  - `RANKER_SERVER_URL=http://host.docker.internal:9090`.


### Compose

- `text-tagger/docker-compose.yml`:
  - publishes `8080:8080` and `8081:8081`;
  - uses external `gagauz-net`;
  - reads `.env`;
  - points at `http://host.docker.internal:9090`;
  - names the volume `text-tagger-data`;
  - hosts the commented Label Studio toggle block.
- `ranker_server/ranker_server_files/Docker-compose.ranker`:
  - name `gagauz-ranker`;
  - `expose: ["9090"]` only;
  - external `gagauz-net`;
  - `.env` file;
  - volume `ranker_projects`;
  - no Label Studio block.

### Env templates

- `ranker_server/ranker_server_files/.env.template`:
  - `LABEL_STUDIO_API_KEY=change-me`;
  - `LABEL_STUDIO_URL=http://host.docker.internal:8081`.
- `text-tagger/.env.template` uses `http://host.docker.internal:9090`.
- Both URL variables are required at startup and have no fallback:
  `LABEL_STUDIO_URL` in the ranker and `RANKER_SERVER_URL` in text-tagger.
- The local ranker `.env` URL was updated in place; its key was not printed.
- Created the ignored `/workspace/text-tagger/.env` locally with a generated
  session secret and the same service key as the ranker; secret values were not
  printed. Recreate it from `.env.template` on other machines.

### §60 hardening

- `ranker_server/ranker_server_files/project.py`:
  - added `InvalidProjectName` and `validate_project_name`;
  - allows only `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`;
  - applies validation in `ProjectState` and `ProjectRegistry.load_or_create`;
  - skips invalid project directory names during Label Studio-ID lookup.
- `ranker_server/ranker_server.py`:
  - registers a Flask 400 handler for `InvalidProjectName`.
- `ranker_server/ranker_server_files/nlp/trainer.py`:
  - added `_run_lmplz`;
  - removed both `shell=True` calls;
  - uses list args and explicit file handles.
- SQL audit:
  - text-tagger HTTP paths do not use `subprocess`/`os.system`;
  - all data-bearing SQL uses placeholders;
  - the dispatch status list is validated against an allowlist before its
    placeholder string is built;
  - the only remaining SQL f-string is the internal integer
    `PRAGMA busy_timeout` (SQLite rejects bind parameters there).
  - added a regression test proving an injected status is rejected before SQL.
- No code changes to `/debug` or `/setup`.

### Documentation

- Rewrote this handoff.
- Updated `GENERAL-PLAN.md` §60 and added §64 for local-dev orchestration.
- Updated root `README.md` for `RUN.bat`, internal-only ranker, network, env, and
  ETL helper name.
- Updated `text-tagger/README.md` for the new topology, `RUN.bat`, ranker-first
  startup, network,
  volume, and internal ranker URL.
- Updated `initial_etl_raw_corpus/build_utils/README.md` for `RUN.bat` and
  `pre_run.bat.template`.

## Verification

```bash
cd ranker_server
python3 -B -m unittest discover -s tests -p 'test_*.py'
python3 -B -m py_compile ranker_server.py ranker_server_files/project.py \
  ranker_server_files/nlp/trainer.py tests/test_ranker_server.py
```

Results:

- Full suite: `287 tests, 0 skipped, OK`.
- Focused project-name validation: `3 tests, OK`.
- Focused dispatch-status validation: `3 tests, OK`.
- `py_compile`: OK.
- text-tagger Python suite: `118 tests, OK`.
- text-tagger Node logic tests: all passed.
- Both compose files parse as valid YAML; each contains only its intended service.
- Corpus Markdown and batch files use CRLF; Python/YAML/env files use LF.
- Docker is unavailable in this environment (`docker: command not found`), so
  container startup and port checks must be run on Windows.

Windows runtime checks still required:

- Run ranker `RUN.bat` and text-tagger `RUN.bat`.
- Confirm `docker ps` publishes `8080`, `8081`, and `9090`.
- Confirm text-tagger reaches `host.docker.internal:9090`.
- Confirm ranker reaches `host.docker.internal:8081`.

## Remaining

- Docker runtime verification on the Windows host.
- Rotate the old exposed API key.
- No commit or push has been made.
