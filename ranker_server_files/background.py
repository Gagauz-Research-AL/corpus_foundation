import json
import os
import threading
import time
from datetime import datetime


def start_background_rebuild(project):
    if project._rebuilding:
        return
    project._rebuilding = True
    t = threading.Thread(target=background_rebuild, args=(project,), daemon=True)
    t.start()


def background_rebuild(project):
    tagged_before = len(project.ranker._tagged_texts)
    try:
        if not tagged_before:
            print(f"[{project.name}] Background rebuild: no tagged sentences, skipping")
            project._rebuilding = False
            return

        t0 = time.time()
        project.ranker._train_models()
        train_time = time.time() - t0
        print(f"[{project.name}] Trained {len(project.ranker._tagged_texts)} sentences in {train_time:.2f}s")

        new_scores = []
        new_crashing = []

        t1 = time.time()
        for s in project._sentences:
            if s["index"] in project._dispatched_indices:
                continue

            try:
                score = project.ranker.score_sentence(s["text"], project.known_words)
                new_scores.append({"idx": s["index"], "score": score})
            except Exception as e:
                print(f"[{project.name}] scoring crashed idx={s['index']}: {e}")
                new_crashing.append({
                    "idx": s["index"],
                    "text": s["text"][:500],
                    "file_name": s["file_name"],
                    "page_nr": s["page_nr"],
                    "sentence_index": s["sentence_index"],
                    "total": s["total"],
                    "error": str(e)[:200],
                    "added": datetime.utcnow().isoformat(),
                })

        new_scores.sort(key=lambda x: -x["score"])
        project._cached_scores = new_scores
        save_crashing(project, new_crashing)
        score_time = time.time() - t1

        print(f"[{project.name}] Scored {len(new_scores)} sentences in {score_time:.2f}s"
              f" ({len(new_scores)/max(score_time, 0.001):.0f} sentences/s),"
              f" {len(new_crashing)} crashed")
    except Exception as e:
        print(f"[{project.name}] Background rebuild failed: {e}")
    finally:
        project._rebuilding = False
        if len(project.ranker._tagged_texts) > tagged_before:
            start_background_rebuild(project)


def load_crashing(project):
    if not os.path.exists(project.crashing_path):
        return []
    with open(project.crashing_path, "r") as f:
        return [json.loads(line) for line in f if line.strip()]


def save_crashing(project, entries):
    with open(project.crashing_path, "w") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")