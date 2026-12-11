import json
import os
import shutil
import time

RANKER_TEST_DIR = "/tmp/ranker_test"
os.environ["RANKER_PROJECTS_DIR"] = RANKER_TEST_DIR

from ranker_server_files.background import (
    load_crashing, save_crashing, start_background_rebuild,
)
from ranker_server_files.dispatch import get_next_batch
from ranker_server_files.project import ProjectRegistry, project_registry
from tagger_files.utils import extract_words, strip_tags

SOURCE_IMPORT = "labelstudio_import.json"


def _prepare_project():
    if os.path.exists(RANKER_TEST_DIR):
        shutil.rmtree(RANKER_TEST_DIR)

    project_dir = os.path.join(RANKER_TEST_DIR, "Default")
    os.makedirs(project_dir, exist_ok=True)

    with open(SOURCE_IMPORT) as f:
        all_tasks = json.load(f)

    manifest = os.path.join(project_dir, "import.json")
    with open(manifest, "w") as f:
        json.dump(all_tasks, f, ensure_ascii=False, indent=2)
    print(f"  Wrote {len(all_tasks)} tasks to {manifest}")


def _wait_for_rebuild(project, interval=0.5, timeout=600):
    for _ in range(int(timeout / interval)):
        if not project._rebuilding:
            return
        time.sleep(interval)
    raise TimeoutError(
        f"Background rebuild did not finish in {timeout}s"
    )


def main():
    print("=" * 60)
    print("  ranker_server_test — pre-emptive logic test")
    print("  Exercises server logic without Flask/Label Studio: batch")
    print("  selection, accept->retrain->rerank, crash persistence.")
    print(f"  Sandbox: {RANKER_TEST_DIR}")
    print("=" * 60)

    project_registry._projects.clear()
    _prepare_project()

    print(f"\n[1] Loading project from full corpus...")
    project = project_registry.load_or_create("Default")
    assert project is not None
    total = len(project._sentences)
    print(f"    ✓ Project loaded: {total} sentences")

    print(f"\n[2] Initial batch (novelty fallback, no cache)...")
    batch = get_next_batch(project, 3)
    assert len(batch) == 3
    print(f"    ✓ Top-3 scores: "
          f"{batch[0]['score']:.4f}, {batch[1]['score']:.4f}, {batch[2]['score']:.4f}")

    BATCH_PER_ROUND = 10000
    snapshots = []
    for round_nr in range(1, 4):
        print(f"\n{'='*60}")
        print(f"  Round {round_nr}")
        print(f"{'='*60}")

        batch = get_next_batch(project, BATCH_PER_ROUND)
        assert len(batch) == BATCH_PER_ROUND

        top = batch[0]
        top_text = strip_tags(project._sentences[top["idx"]]["text"])
        snapshots.append({
            "round": round_nr,
            "idx": top["idx"],
            "text": top_text,
            "score_before": top["score"],
            "known_words_before": len(project.known_words),
        })
        print(f"  Top: idx={top['idx']}, score={top['score']:.4f}")
        print(f"  Text: {top_text[:80]}...")

        project.known_words.update(extract_words(top_text))
        project.ranker._tagged_texts.append(top_text)
        project.tagged_data.append({
            "original": top_text,
            "corrected": top_text,
            "rejected": False,
            "author": {
                "author_id": "user-test",
                "author_username": "test",
            },
            "source": {
                "file_name": project._sentences[top["idx"]]["file_name"],
                "relative_path": project._sentences[top["idx"]].get("relative_path", ""),
                "page_nr": project._sentences[top["idx"]]["page_nr"],
                "sentence_index": project._sentences[top["idx"]]["sentence_index"],
                "total_sentences": project._sentences[top["idx"]]["total"],
            },
        })
        ProjectRegistry._save_manual_tagged(project)
        project._dispatched_indices.add(top["idx"])

        print(f"  Triggering background rebuild (train + rerank all)...")
        start_background_rebuild(project)
        _wait_for_rebuild(project)
        assert not project._rebuilding

        remaining = total - len(project._dispatched_indices)
        assert len(project._cached_scores) == remaining, \
            f"Expected {remaining}, got {len(project._cached_scores)}"
        first = project._cached_scores[0]
        print(f"  Rebuild done — top cached: idx={first['idx']}, score={first['score']:.4f}  "
              f"(dispatched: {len(project._dispatched_indices)}, remaining: {remaining})")

        if round_nr > 1:
            assert first["score"] != snapshots[round_nr - 2]["score_before"], \
                "Score should change after model retrains with new data"

    total_dispatched = len(project._dispatched_indices)
    print(f"\n{'='*60}")
    print(f"  Score comparison: before vs after {total_dispatched} accepted sentences")
    print(f"{'='*60}")
    print(f"{'Round':>6} {'Idx':>6}  {'Pre-Words':>10}  {'Before':>10}  {'After':>10}  {'Δ':>10}")
    for snap in snapshots:
        after = project.ranker.score_sentence(snap["text"], project.known_words)
        delta = after - snap["score_before"]
        arrow = "⬇" if delta < 0 else "⬆"
        print(f"{snap['round']:>6} {snap['idx']:>6}  "
              f"{snap['known_words_before']:>10}  "
              f"{snap['score_before']:>10.4f}  {after:>10.4f}  "
              f"{delta:>+10.4f}  {arrow}")

    print(f"\n{'='*60}")
    print(f"  Full dataset timing pass (scoring all remaining)")
    print(f"{'='*60}")
    start_background_rebuild(project)
    _wait_for_rebuild(project)

    print(f"\n[3] Crashing file roundtrip...")
    entries = [
        {"idx": 0, "text": "test", "file_name": "x.pdf", "page_nr": 0,
         "sentence_index": 1, "total": 1, "error": "test error",
         "added": "2026-07-29T10:00:00"},
    ]
    save_crashing(project, entries)
    loaded = load_crashing(project)
    assert len(loaded) == 1
    assert loaded[0]["error"] == "test error"
    save_crashing(project, [])
    assert len(load_crashing(project)) == 0
    print(f"    ✓ Crashing file cleared")

    print(f"\n[4] Double-rebuild guard...")
    assert not project._rebuilding
    start_background_rebuild(project)
    assert project._rebuilding
    start_background_rebuild(project)
    print(f"    ✓ Guard works (_rebuilding={project._rebuilding})")
    _wait_for_rebuild(project)
    assert not project._rebuilding

    print(f"\n{'='*60}")
    print(f"  ALL TESTS PASSED")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()