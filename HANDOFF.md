# HANDOFF — remove legacy V1/tagger/XML and make the pipeline unversioned

> Completed handoff. Status: implemented and verified on 2026-12-12.
> Do not commit or push unless the human explicitly asks.

## Goal

Collapse the V1/V2 split into one pipeline:

- Delete the V1 ETL scripts and every corpus XML-tag behavior.
- Keep the metadata-based V2 implementation and rename it to unversioned names.
- Relocate the live NLP modules out of `ranker_server/tagger_files/`.
- Delete the old terminal tagger CLI.
- Update tests, Docker/build files, and active documentation.
- Preserve local data by archiving old V1 outputs before reusing their names.

## Key decisions

- V1 is removed, not kept for reference in the active repository.
- V2 becomes the standard; scripts, outputs, and tests lose the `_v2` suffix.
- `ranker_server/tagger_files/` is not deleted blindly. The ranker server still
  imports `scorer`, `sentence_ranker`, `sentence_splitter`, `trainer`, and
  `utils`; move those to `ranker_server/ranker_server_files/nlp/` first.
- Delete root `utils.py`. It is only imported by V1
  `initial_etl_raw_corpus/extract_text.py`. The live tokenizer/scoring helpers
  are `ranker_server/tagger_files/utils.py` and move to the new NLP package.
- `<candidate>`, `<hyphenated>`, `<romanism>`, and `<unknown>` are V1 XML tags.
  Remove their generation, parsing, stripping, tests, and active docs.
- Number normalization placeholders are not XML and must stay:
  - `数` for Morfessor
  - `<|number|>` for SentencePiece
- Remove `TAG_RE`, `strip_tags`, and all XML-stripping calls from the ranker.
- Keep the Label Studio UI XML config; it is UI configuration, not corpus XML.
- Keep rejecting legacy `data.underlines` and word-only tags with
  `MalformedTagError`. That rejects V1 payloads; it does not support them.
- Delete root `tests/`; `ranker_server/tests/` is the canonical suite.
- Active docs must stop describing a V1/V2 split. Historical GENERAL-PLAN
  sections may retain old names with a historical note.

## Collision-safe order

The new names collide with existing V1 scripts and local V1 outputs, so use this
order:

1. Archive old V1 local outputs to:
   `/tmp/opencode/corpus_foundation_legacy_v1_outputs_<timestamp>/`
   Include:
   - `initial_etl_raw_corpus/raw_corpus.json`
   - `initial_etl_raw_corpus/dehyphenised_corpus.json`
   - `initial_etl_raw_corpus/dehyphenised_failed.json`
   - `initial_etl_raw_corpus/deromanised_corpus.json`
   - `initial_etl_raw_corpus/labelstudio_import.json`
   - old `initial_etl_raw_corpus/build_utils/output/`
2. Delete V1 scripts and helpers.
3. Delete root `tests/` and `tagger.py`.
4. Move the live NLP modules to `ranker_server_files/nlp/`.
5. Rename V2 scripts, tests, and outputs to the new names.
6. Update imports, Docker/build scripts, tests, and docs.
7. Run verification.

## Script renames

| Current | New |
|---|---|
| `initial_etl_raw_corpus/mark_files_v2.py` | `initial_etl_raw_corpus/mark_files.py` |
| `initial_etl_raw_corpus/extract_text_v2.py` | `initial_etl_raw_corpus/extract_text.py` |
| `initial_etl_raw_corpus/dehyphenise_v2.py` | `initial_etl_raw_corpus/dehyphenise.py` |
| `initial_etl_raw_corpus/deromanise_v2.py` | `initial_etl_raw_corpus/deromanise.py` |
| `initial_etl_raw_corpus/labelstudio_export_v2.py` | `initial_etl_raw_corpus/labelstudio_export.py` |

Delete the V1 files with these names before renaming the V2 files.

## Test renames

| Current | New |
|---|---|
| `ranker_server/tests/test_mark_files_v2.py` | `ranker_server/tests/test_mark_files.py` |
| `ranker_server/tests/test_extract_text_v2.py` | `ranker_server/tests/test_extract_text.py` |
| `ranker_server/tests/test_dehyphenise_v2.py` | `ranker_server/tests/test_dehyphenise.py` |
| `ranker_server/tests/test_deromanise_v2.py` | `ranker_server/tests/test_deromanise.py` |
| `ranker_server/tests/test_labelstudio_export_v2.py` | `ranker_server/tests/test_labelstudio_export.py` |
| `ranker_server/tests/test_pipeline_v2.py` | `ranker_server/tests/test_pipeline.py` |
| `ranker_server/tests/test_ranker_server_v2.py` | `ranker_server/tests/test_ranker_server.py` |

Delete the entire root `tests/` tree.

## Output renames

| Current | New |
|---|---|
| `raw_corpus_v2.json` | `raw_corpus.json` |
| `dehyphenised_corpus_v2.json` | `dehyphenised_corpus.json` |
| `dehyphenised_failed_v2.json` | `dehyphenised_failed.json` |
| `deromanised_corpus_v2.json` | `deromanised_corpus.json` |
| `labelstudio_import_v2.json` | `labelstudio_import.json` |
| `registry.json` | unchanged |

Also rename:

```text
ranker_server/deps/labelstudio_import_v2.json
→ ranker_server/deps/labelstudio_import.json
```

## Code and build changes

- Move to `ranker_server/ranker_server_files/nlp/`:
  - `scorer.py`
  - `sentence_ranker.py`
  - `sentence_splitter.py`
  - `trainer.py`
  - `utils.py`
- Delete `ranker_server/tagger_files/`, including ignored local model artifacts
  and its `.gitignore`.
- Change `SentenceRanker.models_dir` default from `"tagger_files"` to `"models"`.
- Update imports in:
  - `ranker_server/ranker_server_files/project.py`
  - `ranker_server/ranker_server_files/dispatch.py`
  - `ranker_server/ranker_server_files/handlers.py`
  - `ranker_server/ranker_server_files/manual_corpus.py`
  - both `ranker_server_test.py` copies
  - canonical tests and trainer stubs
- Remove `strip_tags`/`TAG_RE`; replace `strip_tags(text)` with plain text.
- Update V2 script defaults and CLI help to the unversioned input/output names.
- Update:
  - `initial_etl_raw_corpus/build_utils/Docker.ingest`
  - `initial_etl_raw_corpus/build_utils/run_all_scripts.sh`
  - `ranker_server/build_utils/build_run_ranker_srv.bat`
  - `ranker_server/ranker_server_files/Dockerfile.ranker`
- Remove `COPY tagger_files/` from the ranker Dockerfile.
- Update the deps copy/COPY to `deps/labelstudio_import.json`.
- Remove obsolete `tagger_files` rules from `.gitignore`.

## XML and exploratory cleanup

- Delete V1 scripts:
  - `mark_files.py`
  - `extract_text.py`
  - `dehyphenise.py`
  - `deromanise.py`
  - `labelstudio_export.py`
  - `dehyphenise_util.py`
  - root `utils.py`
- Remove `<candidate>`/`<hyphenated>`/`<romanism>` handling from:
  - `exploratory_scripts/count_word_occurrences.py`
  - `exploratory_scripts/n_gram_util.py`
  - `exploratory_scripts/sentence_piece_model.py`
- Delete or regenerate `exploratory_scripts/occurences.txt`; it currently has
  9,370 legacy XML-tag lines.
- Keep the canonical input/output paths in exploratory scripts, now backed by
  the renamed V2 artifacts.
- Remove `<candidate>` cases from tests that existed only to test XML stripping.
- Keep number-normalization tests using `数` and `<|number|>`.

## Documentation changes

- `README.md`:
  - Remove the entire V1 legacy section.
  - Remove the Terminal CLI Tagger.
  - Describe one unversioned pipeline.
  - Update run order, stage names, output table, repository layout, container
    contents, Shared State, SentencePiece notes, key decisions, and pitfalls.
  - Keep the Label Studio UI XML config.
- `USAGE.md`:
  - Remove `(v2)` and the legacy-script relationship section.
  - Use `mark_files.py`.
- `GENERAL-PLAN.md`:
  - Add the new cleanup section after §61.
  - Update active constraints/layout references.
  - Leave historical sections intact with a historical-name note.
- `HANDOFF.md`: this file.

## Verification

```bash
cd ranker_server
python3 -B -m unittest discover -s tests -p 'test_*.py'
python3 -B -m unittest tests.test_ranker_server tests.test_e2e_alignment
```

Also verify:

```bash
git grep -n '_v2\.py\|_v2\.json' -- ':!GENERAL-PLAN.md'
git grep -n '<candidate>\|<hyphenated>\|<romanism>\|<unknown>\|strip_tags\|TAG_RE' -- '*.py' '*.md' '*.sh' '*.bat'
git diff --check
```

Expected:

- No active references to `tagger_files`, `tagger.py`, `_v2.py`, or `_v2.json`.
- No active XML corpus-tag handling or tests.
- Number placeholders `数` and `<|number|>` still work and remain tested.
- Canonical suite passes.
- No commit or push unless requested.

## Completion (2026-12-12)

- Old V1 outputs archived at
  `/tmp/opencode/corpus_foundation_legacy_v1_outputs_20261212_153916/`.
- Original `ranker_server/tagger_files/` archived at
  `/tmp/opencode/corpus_foundation_tagger_files_20261212_153916/`.
- V1 scripts, helpers, root tests, `tagger.py`, root `utils.py`, and
  `exploratory_scripts/occurences.txt` removed.
- Live NLP modules moved to `ranker_server/ranker_server_files/nlp/`; the
  `tagger_files` package is gone.
- V2 scripts, tests, outputs, and deps renamed to unversioned names; imports,
  defaults, Docker/build files, `.gitignore`, and exploratory scripts updated.
- `README.md`, `USAGE.md`, and `build_utils/README.md` describe one unversioned
  pipeline; active XML/tagger/V2 references are removed.
- Verification passed:
  - `cd ranker_server && python3 -B -m unittest discover -s tests -p 'test_*.py'`
    (288 tests, 1 skipped).
  - `git grep` acceptance scan: no active `tagger.py`, `tagger_files`,
    `strip_tags`, `TAG_RE`, `_v2.py`, `_v2.json`, or corpus XML tags.
  - `python3 -m py_compile` on the changed Python modules.
  - `git diff --check`.
- No commit or push was made.
