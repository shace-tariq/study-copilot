# AI study assistant

Upload your lecture notes. Ask questions and get answers that point to the exact page, test yourself with
generated quizzes, and review flashcards on the day you are about to forget them.

![The front page, with a sample answer and its source](docs/img/home.png)

**Code:** [shace-tariq/study-copilot](https://github.com/shace-tariq/study-copilot) · [![CI](https://github.com/shace-tariq/study-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/shace-tariq/study-copilot/actions/workflows/ci.yml)

**Live demo:** [study-copilot on Streamlit](https://study-copilot-3qebvmdni4ehg7iuodhjkc.streamlit.app/). One click opens a guest
account with a sample course. The app sleeps when nobody visits, so the first load can take a while.

This is the capstone of a five-project portfolio. It puts the other four to work:

| Project | What it does here |
|---|---|
| 1. [Chat with your documents](https://github.com/shace-tariq/PageCite) | Retrieval and page citations, used as a package |
| 2. [Urdu text classifier](https://github.com/shace-tariq/urdu-news-classifier) | The model behind project 4 |
| 3. [LLM eval dashboard](https://github.com/shace-tariq/llm-eval-dashboard) | Scores Q&A and quizzes before a release |
| 4. [MLOps pipeline](https://github.com/shace-tariq/urdu-mlops-serving) | The API that tags Urdu notes by subject |

## What it does

- **Cited Q&A.** Every answer names its page, and clicking it opens the page with the matching sentence
  highlighted. If the notes don't cover the question, the app says so.
- **Quizzes** at three levels, multiple choice and written. Written answers are graded with feedback, and
  mistakes turn into flashcards with one click.
- **Flashcards with spaced repetition** (SM-2), due by calendar day in your own time zone.
- **Subject tags** for uploaded notes, accounts, saved decks, review history and progress charts.

| A cited page | Today |
|---|---|
| ![The cited page with the source sentence highlighted](docs/img/ask.png) | ![Cards due and courses](docs/img/today.png) |
| **Quiz results** | **Flashcard review** |
| ![Quiz results](docs/img/quiz.png) | ![Flashcard review](docs/img/review.png) |

## The interesting part: generated questions are checked by code

A model that writes a quiz can also invent a fact and a page number to go with it. So each generated item must
include a word-for-word quote from the notes, and plain code then checks it:

1. Is the quote really in the notes? If not, the item is thrown away.
2. Is it on the page the model claimed? If it is on another page, the page is corrected.
3. Does a multiple-choice question have four different options and exactly one matching the answer?
4. Is it a repeat?

A second round replaces what was dropped, and the app tells you how many were. This proves that the source
exists. It does not prove that the wrong options are wrong, which is what the eval dashboard's judge is for.

The design, data model and trade-offs are on one page: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Run it

```powershell
git clone https://github.com/shace-tariq/study-copilot ai-study-assistant
cd ai-study-assistant
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        # add an AI key; optional
streamlit run ui/app.py
```

One command starts everything, with SQLite as the database. The first run downloads two small retrieval models
(about 220 MB). Without a key, the sample course, its quiz and all reviews still work.

With Docker, as three services (Postgres, API, UI): `docker compose up --build`, then http://localhost:8501.
API docs are at http://localhost:8100/docs.

### AI providers

| `LLM_PROVIDER` | Key | Notes |
|---|---|---|
| `anthropic` (default) | `ANTHROPIC_API_KEY` | Haiku for Q&A, cards and tags; Sonnet for quizzes and grading |
| `gemini` | `GEMINI_API_KEY` | Has a free tier. Google may use free-tier content to improve its products, so don't upload private notes |
| `openai_compatible` | `LLM_API_KEY`, `LLM_BASE_URL` | Groq, OpenRouter, Ollama and others with JSON schema output. Also set `FAST_MODEL` and `SMART_MODEL` |

### Urdu notes

Set `CLASSIFIER_URL` to project 4's API: `https://urdu-classifier-api.onrender.com`, or
`http://localhost:8000` if you run it yourself. Notes in Urdu script are then tagged by its
classifier. It was trained on news, so it knows four subjects: business, entertainment, science and technology,
and sports. If it is down, uploads still work and the note stays untagged.

## Results

Retrieval on the sample course: 21 questions, 8 pages (`python scripts/eval_retrieval.py`, no key needed).

| Reranker | Right page first | In top 3 | Time per question (4 CPU cores) |
|---|---|---|---|
| **ms-marco-MiniLM-L-6-v2** (used here) | 95% | 100% | 0.18 s |
| bge-reranker-base (project 1's default) | 95% | 100% | 1.01 s |

Same accuracy, five times faster, and a twelfth of the size, so the small one won. This is a small, easy test:
one missed question is 5 points, so treat it as a sanity check.

**Answer and quiz quality are not measured yet.** They need a live AI key. With one set, and
[llm-eval-dashboard](https://github.com/shace-tariq/llm-eval-dashboard) cloned next to this folder (named `ai-study-assistant`):

```bash
# cited Q&A, scored by project 3 (run from this folder)
PYTHONPATH=../llm-eval-dashboard python -m evals run eval/suite.yaml
PYTHONPATH=../llm-eval-dashboard python -m evals gate study-qa --min-pass 0.8

# ten quizzes, then project 3's checks
python scripts/eval_quizzes.py
cd ../llm-eval-dashboard
python -m evals quiz ../ai-study-assistant/eval/results/quizzes.jsonl --pdfs ../ai-study-assistant/eval/results/pdfs
```

In PowerShell, set the path first with `$env:PYTHONPATH="..\llm-eval-dashboard"`.

## Tests

`pip install -r requirements-dev.txt`, then `pytest`. The suite needs no key and no model downloads. It
covers the scheduler, the source checks, both provider adapters, the whole HTTP API including access between
users, and every UI page. CI runs it on SQLite and Postgres.

## Limits

- Scanned PDFs have no text layer and are rejected. OCR would be the next step.
- The embedding model is English only. For Q&A over Urdu notes, set `RAG_EMBED_MODEL` to a multilingual model.
- No password reset yet, because that needs an email service.
- Refreshing the browser tab logs you out. Your data is saved.
