"""Is the right page found? Real embedding and reranking models, no AI key.

    python scripts/eval_retrieval.py
    python scripts/eval_retrieval.py --rerankers cross-encoder/ms-marco-MiniLM-L-6-v2
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["DATA_DIR"], os.environ["DATABASE_URL"] = _tmp.name, f"sqlite:///{_tmp.name}/eval.db"

from studyapp import rag  # noqa: E402
from studyapp.db import SessionLocal  # noqa: E402
from studyapp.evaltarget import eval_course  # noqa: E402
from ragdocs.rerank import get_reranker  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rerankers", nargs="*",
                    default=["cross-encoder/ms-marco-MiniLM-L-6-v2", "BAAI/bge-reranker-base"])
    args = ap.parse_args()
    rows = [json.loads(x) for x in (ROOT / "eval/questions.jsonl").read_text(encoding="utf-8").splitlines()]
    rows = [r for r in rows if r["answerable"]]
    with SessionLocal() as db:
        course = eval_course(db)
        print(f"{len(rows)} questions\n{'reranker':42} hit@1  hit@3  hit@5   MRR  s/question")
        for name in args.rerankers:
            model = get_reranker(name)
            rag.reranker = lambda m=model: m
            rag.search(course, "warm up")
            ranks, start = [], time.perf_counter()
            for r in rows:
                pages = [(h["source"], h["page"]) for h in rag.search(course, r["question"], 5)]
                want = (r["source"], r["page"])
                ranks.append(pages.index(want) + 1 if want in pages else None)
                if ranks[-1] != 1:
                    print(f"  rank {ranks[-1]}: {r['question']}")
            secs = (time.perf_counter() - start) / len(rows)
            hit = [sum(x is not None and x <= k for x in ranks) / len(rows) for k in (1, 3, 5)]
            mrr = sum(1 / x for x in ranks if x) / len(rows)
            print(f"{name:42} {hit[0]:5.0%} {hit[1]:6.0%} {hit[2]:6.0%} {mrr:6.2f} {secs:8.2f}")


if __name__ == "__main__":
    main()
