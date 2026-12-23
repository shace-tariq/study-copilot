"""Generate 10 quizzes from the sample course and save them for project 3's quiz checks. Needs an AI key.

    python scripts/eval_quizzes.py
    cd ../llm-eval-dashboard
    python -m evals quiz ../ai-study-assistant/eval/results/quizzes.jsonl --pdfs ../ai-study-assistant/eval/results/pdfs

Also prints how many items the app's own source check threw away, which is the model's raw error rate.
"""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from studyapp import rag, sample_course  # noqa: E402
from studyapp.db import SessionLocal  # noqa: E402
from studyapp.evaltarget import eval_course  # noqa: E402
from studyapp.generate import generate_quiz, pick_passages  # noqa: E402
from studyapp.llm import LLM, LLMError  # noqa: E402

TOPICS = ["", "data splits and leakage", "regression models", "gradient descent", "overfitting and regularisation",
          "precision, recall and F1", "trees and ensembles", "neural networks", "", "choosing a baseline"]
LEVELS = ["easy", "medium", "hard"]


def main() -> None:
    out = ROOT / "eval" / "results"
    sample_course.build_pdf(out / "pdfs" / sample_course.FILENAME)
    kept, dropped, lines = 0, Counter(), []
    with SessionLocal() as db:
        course = eval_course(db)
        llm = LLM(db, course.user)
        for n, topic in enumerate(TOPICS):
            level = LEVELS[n % 3]
            try:
                g = generate_quiz(llm, pick_passages(course, topic=topic, search=rag.search), n=5, difficulty=level,
                                  topic=topic)
            except LLMError as e:
                sys.exit(f"stopped at quiz {n + 1}: {e}")
            kept += len(g.items)
            dropped.update(p for d in g.dropped for p in d["problems"])
            lines += [json.dumps({"quiz_id": f"quiz{n + 1:02}", "id": f"quiz{n + 1:02}-{i}",
                                  "difficulty": level, **item}, ensure_ascii=False)
                      for i, item in enumerate(g.items, 1)]
            print(f"quiz {n + 1:2} {level:7} {len(g.items)} kept, {len(g.dropped)} dropped  "
                  f"{topic or '(whole course)'}")
    path = out / "quizzes.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{kept} questions kept, dropped for: {dict(dropped) or 'nothing'}\nsaved {path}")


if __name__ == "__main__":
    main()
