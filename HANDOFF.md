# HANDOFF — remove manual-corpus buffered mode (§61)

> Completed handoff. Status: implemented and verified on 2026-12-12.
> Do not commit or push unless the human explicitly asks.

## Context

- The previous legacy/XML cleanup is complete and pushed in commit `abd7991`.
- That commit also established the Windows-compatible line-ending standard:
  `.gitattributes`, `.editorconfig`, CRLF for Markdown/batch files, and LF for
  scripts, Docker, and exact character/data files.
- The next planned item was §61: remove the manual-corpus buffered writer.

## User request

> remove buffered mode for writing the approved corpus, right now it's useless,
> and with db introduction, it doesn't really help much

## Goal

- Remove the opt-in in-memory buffered writer for approved manual-corpus writes.
- Make every accepted webhook upsert commit to SQLite before the 2xx ACK.
- Return HTTP 400 for invalid records and HTTP 500 for storage/write failures.
- Delete the periodic flusher, dirty-identity set, flush-on-close/export path,
  and both `RANKER_MANUAL_CORPUS_*` environment variables.
- Preserve the SQLite schema, identity rules, API shape, export format, and
  text-tagger behavior.

## Key decisions

- Immediate SQLite writes are now the only mode.
- `ManualCorpusStore.upsert()` writes through `self._repository.upsert(entry)`
  before mutating `tagged_data`, caches, or the dataset revision. A failed write
  leaves memory and HTTP state unchanged.
- `handlers.handle_webhook()` returns 201 only after the SQLite upsert succeeds.
  `_persist_manual_entry()` maps invalid records to 400 and write failures to 500.
- Async dispatch/training still runs after the 201 and does not change the
  persistence ACK/NACK.
- Export reads committed SQLite rows directly; it no longer flushes pending
  writes.
- `register_atexit_flush` became `register_atexit_close`; shutdown only closes
  the repository.
- No text-tagger changes, no database migration, and no `new-word` work.

## Changes

- `ranker_server/ranker_server_files/config.py`
  - Removed `MANUAL_CORPUS_BUFFERED_MODE`, `MANUAL_CORPUS_FLUSH_SECONDS`,
    `_parse_bool_env`, and `_parse_positive_int_env`.
  - Kept `_parse_choice_env` for `RANKER_TOKENIZER`.
- `ranker_server/ranker_server_files/manual_corpus.py`
  - Removed `ManualCorpusPeriodicFlusher`, `_default_timer_factory`, `_dirty`,
    `_flusher`, `_pending_entries`, `_flush_pending`, and `flush`.
  - Simplified `ManualCorpusStore.__init__` to
    `(project, db_path, export_path, entries)`.
  - Made every upsert write SQLite before memory mutation.
  - Renamed the atexit helper and simplified `close`.
- `ranker_server/ranker_server_files/project.py`
  - Removed buffered arguments and renamed the atexit import/call.
- `ranker_server/ranker_server_files/Dockerfile.ranker`
  - Removed the commented buffered-mode line and the flush-interval `ENV`.
- `ranker_server/tests/test_ranker_server.py`
  - Removed fake timers/factories, buffered tick/close/retry tests, and
    bool/positive-int parser tests.
  - Added a webhook test asserting a repository write failure returns 500 with
    no mutation of `tagged_data`, caches, revision, or stored rows.
- `README.md`
  - Removed both buffered-mode environment rows.
  - Rewrote the persistence paragraph as immediate-only with the 500 NACK path.
- `GENERAL-PLAN.md`
  - Marked §61 completed, recorded completion details, and updated §36/§47
    historical notes.

## Verification

```bash
cd ranker_server
python3 -B -m unittest discover -s tests -p 'test_*.py'
python3 -B -m unittest tests.test_ranker_server tests.test_e2e_alignment
```

Results:

- Full suite: 283 tests, 0 skipped, OK (strict lorem bootstrap enabled).
- Targeted suite: 167 tests, OK.
- `python3 -m py_compile` on changed modules: OK.
- `git diff --check`: clean.
- Acceptance grep: no remaining references to buffered mode, flush seconds,
  periodic flusher, timer factory, or the removed env parsers.

## Follow-up: strict lorem integration test (2026-12-12)

- The test previously pointed at an untracked lorem file under the refactored
  path and could not be run from the repository fixtures.
- Added the text-only fixture
  `ranker_server/tests/fixtures/lorem_ipsum.txt`; no KenLM binaries or model
  artifacts were added to Git.
- Added `LM number fitler test/` to `.gitignore` so the experiment directory and
  its binaries/models cannot be committed accidentally.
- Added `ranker_server/tests/_test_deps.py`, which installs Morfessor into the
  ignored `ranker_server/tests/.test-deps` folder and finds or builds KenLM
  there. No environment variables or manual setup are required.
- Verified with the normal system Python, no extra parameters:

```bash
cd ranker_server
python3 -B -m unittest tests.test_ranker_ranking_lorem.StrictLoremRankingTests -v
python3 -B -m unittest discover -s tests -p 'test_*.py'
```

- Result: strict lorem test OK (top 10 is 10 lorem / 0 Gagauz); full suite 283
  tests, 0 skipped.

## Status

- Strict lorem integration test now auto-bootstraps and runs in the normal
  suite; no binary artifacts were added to Git.
- §61 is complete locally; no commit or push was made for this follow-up.
- Next remaining backlog: §58 manual bank-distribution follow-up and §20 local
  text-tagger authentication.
