# Architecture

One page: what runs, what is stored, and why the boundaries are where they are.

## Services

```mermaid
flowchart LR
  U[Browser] --> UI[Streamlit UI<br/>ui/]
  UI -->|HTTP + bearer token| API[FastAPI<br/>studyapp/api.py]
  API --> DB[(Postgres or SQLite<br/>users, notes text, decks,<br/>quizzes, reviews)]
  API --> RAG[ragdocs package<br/><b>Project 1</b>]
  RAG --> VS[(Chroma<br/>one collection per course)]
  API -->|Q&A, cards, tags: fast model<br/>quizzes, grading: smart model| C[Claude, Gemini or<br/>OpenAI-compatible API]
  API -->|Urdu notes: POST /predict| CLF[Classifier API<br/><b>Project 4</b>]
  CLF -.serves.-> M[Urdu classifier<br/><b>Project 2</b>]
  E[Eval dashboard<br/><b>Project 3</b>] -.scores Q&A and quizzes<br/>before a release.-> API
```

## How the earlier projects plug in

| Project | Used as | Boundary | If it is down |
|---|---|---|---|
| 1. RAG | Python package in `vendor/ragdocs` (pinned copy, `scripts/sync_vendor.py`) | `studyapp/rag.py` is the only importer | Not applicable, runs in process |
| 2. Classifier | The model behind project 4 | Never called directly | See project 4 |
| 3. Eval dashboard | Offline tool, run before a release | JSONL files in `eval/` | App unaffected |
| 4. Classifier API | HTTP service, URL in `CLASSIFIER_URL` | `studyapp/tagging.py` | Upload succeeds, the note is just untagged |

A package for retrieval and a service for the classifier is deliberate. Retrieval is chatty and needs
the same process as the embedding model. The classifier has its own model, release cycle and
monitoring, and one small request per upload.

## Data model

```mermaid
erDiagram
  USER ||--o{ SESSION : has
  USER ||--o{ COURSE : owns
  USER ||--o{ LLM_CALL : "is billed for"
  COURSE ||--o{ DOCUMENT : contains
  DOCUMENT ||--o{ PAGE : "text per page"
  COURSE ||--o{ DECK : has
  DECK ||--o{ CARD : has
  CARD ||--o{ REVIEW : "history of"
  COURSE ||--o{ QUIZ : has
  QUIZ ||--o{ QUESTION : has
  QUIZ ||--o{ ATTEMPT : "taken as"
  ATTEMPT ||--o{ RESPONSE : has
```

Every row reaches a user through its course, and one helper (`own` in `api.py`) enforces that. Another
user's id gives a 404, not a 403, so ids can't be probed.

## Decisions worth defending

1. **Page text lives in the database, vectors are disposable.** The Chroma folder is rebuilt from the
   `page` table whenever it is missing. A host with a throwaway disk plus a free Postgres still works.
2. **Every generated card and question must quote its source.** The model returns a verbatim quote and
   page. Code checks that the quote is really on that page and drops the item if it is not. The model
   is never trusted to grade its own grounding.
3. **Multiple choice is graded by code, free text by a model.** An exact match to the reference answer
   skips the model too. If grading fails, the answer is marked ungraded, never wrong.
4. **SM-2 is a pure function** (`studyapp/srs.py`), so the schedule is testable without a database or a
   clock. Due dates are calendar days in the user's own time zone: a card due "tomorrow" is ready in
   the morning, not 24 hours later.
5. **A daily cap on model calls** per user, per guest and for the whole site. A public demo with a real
   API key needs one.
6. **Guests get their own throwaway account**, not a shared login, so one visitor can't change what the
   next one sees.
7. **Opaque session tokens, stored hashed.** Logging out really ends a session, which a plain JWT
   can't do.

## Known limits

- Ingestion runs inside the upload request. Fine up to a few hundred pages; beyond that it needs a job
  queue.
- The default embedding model is English only. Set `RAG_EMBED_MODEL` to a multilingual one for Urdu Q&A.
- Tables are created at startup. The first schema change after launch needs Alembic.
- The login throttle is in memory, so it is per process.
