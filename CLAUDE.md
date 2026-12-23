# ai-study-assistant

Study app: cited Q&A, quizzes, flashcards with SM-2. Portfolio project 5 of 5. Design: `docs/ARCHITECTURE.md`.

## Layout
- `studyapp/api.py` – all FastAPI routes. `own()` is the only access check: use it for every row loaded by id
- `studyapp/db.py` – tables (SQLite or Postgres via `DATABASE_URL`); created at startup, no migrations
- `studyapp/rag.py` – the only importer of project 1's `ragdocs` (in `vendor/`, never edit; `scripts/sync_vendor.py`)
- `studyapp/providers.py` – Anthropic, Gemini, OpenAI-compatible adapters; `llm.py` adds caps and the usage log
- `studyapp/generate.py`, `verify.py`, `grading.py` – quiz and card generation, source check, answer grading
- `studyapp/srs.py` – SM-2, pure; `tagging.py` – subject tags (project 4's API for Urdu, fast model otherwise)
- `studyapp/seed.py`, `sample_course.py` – guest account and demo content; `evaltarget.py` – hook for project 3
- `ui/app.py`, `ui/client.py` – Streamlit; starts the API in process unless `API_URL` is set
- `eval/questions.jsonl` – project 1's schema

## Commands
- `streamlit run ui/app.py` (all in one), or `uvicorn studyapp.api:app --port 8100` plus `API_URL=...`
- `pytest`; Postgres too with `TEST_DATABASE_URL=...`; `ruff check .`
- `python scripts/eval_retrieval.py` (no key), `python scripts/eval_quizzes.py` (key)

## Rules
- Never keep a generated item whose quote fails `verify.py`. Don't loosen that check to raise yields.
- All model calls go through `LLM`, or the daily caps and cost log miss them.
- Default models: Haiku 5.5 low for Q&A, cards, tags; Sonnet 5.5 medium for quizzes and grading.
- No AI failure may block an upload or mark an answer wrong.
- Streamlit: a form or widget key must not equal a `st.session_state` key we assign ourselves.
- Never commit `.env`. Don't push or deploy without shace's OK.
