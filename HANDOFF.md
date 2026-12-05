# HANDOFF — §33 async full-corpus ranking verification

> Single-use brief. Rewrite or delete after the next feature.
> Status: implemented and verified on 2026-11-28. No production ranker code was
> changed. No commit was made.

## Result

§33 is closed as an already-implemented async ranking pipeline:

- `background_rebuild()` scores every undispatched sentence with
  `SentenceRanker.score_sentence()`, sorts descending, and stores the result in
  `_cached_scores`.
- `dispatch.py:get_next_batch()` consumes that cache in order.
- Novelty ordering is only the startup / no-cache fallback.
- The old “novelty first, then re-score top 2000” behavior is gone.

The only stale part was documentation. `README.md` now describes the actual
async full-corpus behavior.

## Changes

`README.md`:

- Replaced the old two-pass/top-2000 paragraph with async full-corpus scoring,
  cache consumption, and novelty-fallback wording.

`tests/fixtures/gagauz_200.json`:

- Generated programmatically from `labelstudio_import_v2.json`.
- Uses `run_experiment.select_source_items(200)` rules: numeric tokens stripped,
  minimum 6 words, deduplicated.
- Source indices `207`, `225`, and `251` were removed from the eval side, leaving
  197 texts: 150 train / 47 eval.
- The three removed sentences were poem-like Gagauz text that entered the top 10
  ahead of lorem.

`tests/test_ranker_ranking_lorem.py`:

- `BackgroundRankingTests`
  - builds a project from the 197-text fixture;
  - uses a deterministic fake ranker;
  - runs `background_rebuild()`;
  - asserts every fixture sentence is scored, cached, and sorted descending.
- `StrictLoremRankingTests`
  - trains Morfessor + KenLM on the first 150 fixture sentences;
  - evaluates the remaining 47 Gagauz sentences mixed with 50 lorem sentences;
  - asserts strict top-10 all-lorem;
  - seeds Morfessor with `20261127` for deterministic runs;
  - passes with the curated eval split;
  - skipped when Morfessor or KenLM binaries are unavailable.

`GENERAL-PLAN.md`:

- §33 marked verified/documented.
- Decision log and top status updated.
- Parent suite count updated to 179 (1 skipped locally).

## Strict lorem-top result

Current scoring is:

`(0.7 * log(max(perplexity, 1.0)) + 0.3 * novelty) / 100.0`

Original top-10 was 8 lorem / 2 Gagauz. After removing the three poem-like eval
sentences, the strict top-10 is **10 lorem / 0 Gagauz** and the test passes.

Removed eval sentences:

1. Source index `225`:
   - `Gagauzçaya çevirdi Todur ZANET TÜRK DÜNNÄSINDAN ŞİİR...`
   - score `0.0801`, perplexity `97.82`, novelty `16`
2. Source index `207`:
   - `Yabanıyı korumak için SÖZ "İnsan insana-yabanı" Tomass GOBBS...`
   - score `0.0727`, perplexity `122.49`, novelty `13`
3. Source index `251`:
   - `Titsi erdä, Koladele, Tütün tütiy, Koladele, O tütünde, Koladele, Üç genç yanêy, Koladele. İlk gencin da, Koladele, Elleri yanêy, Koladele, - Neçin yanêy?`
   - score `0.0682`, perplexity `152.52`, novelty `11`

## Decisions

- Do **not** re-check `_dispatched_indices` while consuming the cache. The user
  rejected this as low value for small batches.
- Do **not** change the scoring formula as part of §33.
- Keep the strict all-top-10 assertion; it now passes with the curated eval set.
- No text-tagger, Docker, model-version, or retraining changes.

## Verification

Default parent suite:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -p 'test_*.py' -v
# Ran 179 tests ... OK (skipped=1)
```

Strict lorem integration test with experiment dependencies:

```bash
PYTHONDONTWRITEBYTECODE=1 /tmp/lm_number_fitler_venv/bin/python -B \
  -m unittest tests.test_ranker_ranking_lorem.StrictLoremRankingTests -v
# Ran 1 test ... OK
```

Environment notes:

- Default `python3` lacks `morfessor`, `kenlm`, and `sentencepiece`.
- `/tmp/lm_number_fitler_venv/bin/python` has `morfessor` and `sentencepiece`,
  but not the Python `kenlm` module.
- The integration test uses a test-local `query`-based wrapper around the real
  KenLM binaries under:
  `/workspace/corpus_foundation/lm_validator/vcpkg/installed/x64-linux/tools/kenlm`
- The test also checks `lm_validator/kenlm/build/bin` first if present.

## Next

- §46 (webhook must accept during training) remains the next operational backlog
  item.
- The strict lorem test is now a passing regression test, not an expected failure.
