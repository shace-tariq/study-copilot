"""Study assistant UI.

    streamlit run ui/app.py                                  # everything in one process
    API_URL=http://localhost:8100 streamlit run ui/app.py    # against a separate API
"""
import html
import os
import sys
from datetime import date
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:  # Streamlit Community Cloud passes secrets this way; copy them before the settings are read
    for _k, _v in st.secrets.items():
        if isinstance(_v, (str, int)):
            os.environ.setdefault(_k, str(_v))
except FileNotFoundError:
    pass

from client import ApiError, call, delete, get, post  # noqa: E402

st.set_page_config(page_title="Study assistant", page_icon="📗", layout="centered")
S = st.session_state

st.markdown("""<style>
.card-face{border:1px solid #d5dbd3;border-left:5px solid #1f6f78;background:#fff;border-radius:.5rem;
  padding:2rem 1.6rem;font-size:1.25rem;line-height:1.5;min-height:7rem;margin-bottom:.8rem;
  color:#1d2a2c;overflow-wrap:anywhere}
.card-face.back{border-left-color:#c9772b;font-size:1.1rem}
</style>""", unsafe_allow_html=True)


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word[:-1] + 'ies' if word.endswith('y') else word + 's'}"


def tz() -> str:
    return getattr(st.context, "timezone", None) or "UTC"


def attempt(fn, *args, spinner: str | None = None, **kw):
    """Run an API call; show its error message and return None if it fails."""
    try:
        if spinner:
            with st.spinner(spinner):
                return fn(*args, **kw) or True
        return fn(*args, **kw) or True
    except ApiError as e:
        st.error(str(e))
        return None


def source_popover(course_id: int, source: str, page: int, quote: str = "", key: str = "") -> None:
    """A button that opens the cited page. The page is only fetched when asked for."""
    if not source:
        return
    with st.popover(f"📄 {source}, p. {page}"):
        if quote:
            st.markdown(f"> {quote}")
        if st.button("Show the page", key=f"pg-{key}-{source}-{page}"):
            try:
                got = get(f"/courses/{course_id}/page", source=source, page=page)
                if isinstance(got, bytes):
                    st.image(got)
                else:
                    st.write(got["text"])
            except ApiError as e:
                st.info(str(e))


# ---------- login ----------

def sign_in(result: dict) -> None:
    S.token, S.user = result["token"], result["user"]
    st.rerun()


def login_view() -> None:
    st.title("Study assistant")
    st.write("Upload your lecture notes. Ask questions and get answers that point to the page, "
             "test yourself with quizzes, and review flashcards on the day you're about to forget them.")
    if st.button("Try it with a sample course", type="primary"):
        if r := attempt(post, "/auth/demo", {"timezone": tz()}, spinner="Setting up your sample course..."):
            sign_in(r)
    st.caption("No sign-up. The guest account is yours alone and is deleted after a day.")
    st.divider()
    login, register = st.tabs(["Log in", "Create an account"])
    for tab, path, label in [(login, "/auth/login", "Log in"), (register, "/auth/register", "Create account")]:
        with tab, st.form(path, border=False):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password",
                                     help="At least 8 characters" if path.endswith("register") else None)
            if st.form_submit_button(label):
                if r := attempt(post, path, {"email": email, "password": password, "timezone": tz()}):
                    sign_in(r)


# ---------- pages ----------

def today_page(course, courses) -> None:
    s = get("/stats")
    st.title("Today")
    a, b, c = st.columns(3)
    a.metric("Cards due", s["due"])
    b.metric("Day streak", s["streak"])
    c.metric("Remembered, last 30 days", "–" if s["retention"] is None else f"{s['retention']:.0%}")
    if s["due"]:
        st.button(f"Review {plural(s['due'], 'card')}", type="primary", on_click=lambda: start_review(None))
    elif s["cards"]:
        nxt = next((f for f in s["forecast"] if f["count"]), None)
        st.success("Nothing due. " + (f"Next cards on {date.fromisoformat(nxt['day']):%A %d %B}." if nxt else ""))
    else:
        st.info("No flashcards yet. Add notes to a course, then make a deck from them.")
    st.subheader("Your courses")
    for c in courses:
        with st.container(border=True):
            st.markdown(f"**{c['name']}**")
            st.caption(f"{plural(c['documents'], 'note')} · {plural(c['decks'], 'deck')} · "
                       f"{c['quizzes']} {'quiz' if c['quizzes'] == 1 else 'quizzes'} · {c['due']} due")


def notes_page(course, _) -> None:
    st.title("Notes")
    cid = course["id"]
    files = st.file_uploader("Add notes", type=["pdf", "txt", "md"], accept_multiple_files=True,
                             key=f"up-{S.get('upload_n', 0)}",
                             help="PDF, .txt or .md. The same name replaces the old file.")
    if files and st.button(f"Add {plural(len(files), 'file')}", type="primary"):
        ok = True
        for f in files:
            ok &= bool(attempt(call, "POST", f"/courses/{cid}/documents", files={"file": (f.name, f.getvalue())},
                               spinner=f"Reading {f.name}..."))
        if ok:
            S.upload_n = S.get("upload_n", 0) + 1  # clears the uploader
            st.rerun()
    docs = get(f"/courses/{cid}/documents")
    if not docs:
        st.info("Add a PDF of your lecture notes to start.")
    for d in docs:
        with st.container(border=True):
            left, right = st.columns([5, 1], vertical_alignment="center")
            how = {"classifier": "tagged by the Urdu classifier", "ai": "tagged by AI", "user": "tagged by you"}
            tag = f"{d['subject']} ({how[d['subject_source']]}" if d["subject"] else "no subject"
            if d["subject"]:
                tag += f", {d['subject_score']:.0%} sure)" if d["subject_score"] is not None else ")"
            left.markdown(f"**{d['filename']}**  \n{plural(d['pages'], 'page')} · {tag}")
            with right.popover("Edit"):
                subject = st.text_input("Subject", d["subject"] or "", key=f"sub-{d['id']}")
                if st.button("Save", key=f"save-{d['id']}", disabled=not subject.strip()):
                    if attempt(call, "PATCH", f"/documents/{d['id']}", json={"subject": subject}):
                        st.rerun()
                if st.button("Delete file", key=f"del-{d['id']}"):
                    if attempt(delete, f"/documents/{d['id']}"):
                        st.rerun()


def ask_page(course, _) -> None:
    st.title("Ask your notes")
    cid = course["id"]
    chat = S.setdefault(f"chat-{cid}", [])
    if not course["documents"]:
        st.info("Add notes to this course first.")
        return
    if not chat:
        st.caption("Every answer points to a page. If your notes don't cover it, you'll be told so.")
    for i, m in enumerate(chat):
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            for c in m.get("citations", []):
                source_popover(cid, c["source"], c["page"], key=f"a{i}")
    if q := st.chat_input("Ask about your notes"):
        with st.chat_message("user"):
            st.markdown(q)
        history = [{"role": m["role"], "content": m["content"]} for m in chat[-4:]]
        with st.chat_message("assistant"):
            r = attempt(post, f"/courses/{cid}/ask", {"question": q, "history": history}, spinner="Reading...")
        if r:
            chat += [{"role": "user", "content": q},
                     {"role": "assistant", "content": r["answer"], "citations": r["citations"]}]
            st.rerun()


def start_review(course_id) -> None:
    S.review = {"cards": get("/review", **({"course_id": course_id} if course_id else {})), "done": 0, "show": False}
    S.page = "Flashcards"


def review_view() -> None:
    r = S.review
    if not r["cards"]:
        st.success(f"Done. {plural(r['done'], 'card')} reviewed." if r["done"] else "Nothing is due.")
        if st.button("Back to decks"):
            del S.review
            st.rerun()
        return
    card = r["cards"][0]
    st.progress(r["done"] / (r["done"] + len(r["cards"])), f"{len(r['cards'])} to go")

    def face(text, cls=""):
        st.markdown(f"<div class='card-face {cls}'>{html.escape(text)}</div>", unsafe_allow_html=True)
    face(card["front"])
    if not r["show"]:
        if st.button("Show answer", type="primary", width="stretch"):
            r["show"] = True
            st.rerun()
    else:
        face(card["back"], "back")
        cols = st.columns(4)
        for col, (label, quality, hint) in zip(cols, [
                ("Again", 1, "I forgot. See it again now and tomorrow"), ("Hard", 3, "Right, with real effort"),
                ("Good", 4, "Right after a moment"), ("Easy", 5, "Right at once")]):
            if col.button(label, help=hint, width="stretch", key=f"q{quality}"):
                if attempt(post, f"/cards/{card['id']}/review", {"quality": quality}):
                    r["cards"].pop(0)
                    r["show"] = False
                    if quality < 3:
                        r["cards"].append(card)  # practise again at the end of this session
                    else:
                        r["done"] += 1
                    st.rerun()
        source_popover(card["course_id"], card["source"], card["page"], card["quote"], key=f"c{card['id']}")
    if st.button("Stop for now", type="tertiary"):
        del S.review
        st.rerun()


def cards_page(course, _) -> None:
    st.title("Flashcards")
    if "review" in S:
        review_view()
        return
    cid = course["id"]
    decks = get(f"/courses/{cid}/decks")
    due = sum(d["due"] for d in decks)
    if due:
        st.button(f"Review {plural(due, 'card')} due today", type="primary", on_click=lambda: start_review(cid))
    for d in decks:
        with st.expander(f"{d['title']} · {plural(d['cards'], 'card')} · {d['due']} due"):
            if st.toggle("Show cards", key=f"deck-{d['id']}"):
                for c in get(f"/decks/{d['id']}")["cards"]:
                    left, right = st.columns([6, 1])
                    where = f"  \n*{c['source']}, p. {c['page']}*" if c["source"] else ""
                    left.markdown(f"**{c['front']}**  \n{c['back']}{where}"
                                  f"  \nNext: {date.fromisoformat(c['due']):%d %b}")
                    if right.button("Delete", key=f"dc-{c['id']}", type="tertiary"):
                        if attempt(delete, f"/cards/{c['id']}"):
                            st.rerun()
                with st.form(f"add-{d['id']}", clear_on_submit=True):
                    front, back = st.text_input("Question"), st.text_input("Answer")
                    if st.form_submit_button("Add card") and front.strip() and back.strip():
                        if attempt(post, f"/decks/{d['id']}/cards", {"front": front, "back": back}):
                            st.rerun()
            if st.button("Delete deck", key=f"dd-{d['id']}", type="tertiary"):
                if attempt(delete, f"/decks/{d['id']}"):
                    st.rerun()
    st.subheader("Make a deck from your notes")
    with st.form("new-deck"):
        topic = st.text_input("Topic", placeholder="Leave empty to cover everything")
        count = st.slider("Cards", 5, 20, 10)
        if st.form_submit_button("Make flashcards", disabled=not course["documents"]):
            if r := attempt(post, f"/courses/{cid}/decks", {"topic": topic, "count": count},
                            spinner="Writing cards and checking each one against your notes..."):
                S.flash = made(r, r["cards"], "card")
                st.rerun()


def made(r, n, word) -> str:
    text = f"Made \"{r['title']}\" with {plural(n, word)}."
    return text + (f" {r['dropped']} dropped by the source and duplicate checks." if r["dropped"] else "")


def quiz_page(course, _) -> None:
    st.title("Quizzes")
    if "quiz" in S:
        take_quiz()
        return
    cid = course["id"]
    for q in get(f"/courses/{cid}/quizzes"):
        with st.container(border=True):
            left, mid, right = st.columns([5, 1.2, 1.2], vertical_alignment="center")
            best = "not taken yet" if q["best"] is None else f"best {q['best']:.0%}"
            left.markdown(f"**{q['title']}**  \n{q['difficulty']} · {plural(q['questions'], 'question')} · {best}")
            if mid.button("Start", key=f"s-{q['id']}", type="primary"):
                S.quiz = {"quiz": get(f"/quizzes/{q['id']}")}
                st.rerun()
            if right.button("Delete", key=f"dq-{q['id']}", type="tertiary"):
                if attempt(delete, f"/quizzes/{q['id']}"):
                    st.rerun()
    st.subheader("Make a quiz from your notes")
    with st.form("new-quiz"):
        topic = st.text_input("Topic", placeholder="Leave empty to cover everything")
        a, b, c = st.columns(3)
        level = a.selectbox("Difficulty", ["easy", "medium", "hard"], index=1)
        types = b.selectbox("Questions", ["mixed", "mcq", "short"],
                            format_func={"mixed": "Mixed", "mcq": "Multiple choice", "short": "Written"}.get)
        count = c.number_input("How many", 1, 15, 6)
        if st.form_submit_button("Make quiz", disabled=not course["documents"]):
            if r := attempt(post, f"/courses/{cid}/quizzes",
                            {"topic": topic, "difficulty": level, "types": types, "count": count},
                            spinner="Writing questions and checking each one against your notes..."):
                S.flash = made(r, r["questions"], "question")
                st.rerun()


def take_quiz() -> None:
    quiz, result = S.quiz["quiz"], S.quiz.get("result")
    st.subheader(quiz["title"])
    if result is None:
        with st.form("answers"):
            answers = {}
            for n, q in enumerate(quiz["questions"], 1):
                st.markdown(f"**{n}. {q['question']}**")
                if q["type"] == "mcq":
                    answers[q["id"]] = st.radio(q["question"], q["options"], index=None, key=f"ans-{q['id']}",
                                                label_visibility="collapsed")
                else:
                    answers[q["id"]] = st.text_area(q["question"], key=f"ans-{q['id']}", label_visibility="collapsed",
                                                    placeholder="Answer in a sentence or two", max_chars=3000)
            if st.form_submit_button("Check my answers", type="primary"):
                body = {"answers": {str(k): v or "" for k, v in answers.items()}}
                if r := attempt(post, f"/quizzes/{quiz['id']}/attempts", body, spinner="Checking..."):
                    S.quiz["result"] = r
                    st.rerun()
    else:
        st.metric("Score", "–" if result["score"] is None else f"{result['score']:.0%}")
        if result["ungraded"]:
            st.caption(f"{plural(result['ungraded'], 'written answer')} could not be graded and doesn't count.")
        for n, r in enumerate(result["results"], 1):
            mark = {1.0: "✅", 0.5: "🟡", 0.0: "❌", None: "➖"}[r["score"]]
            with st.container(border=True):
                st.markdown(f"{mark} **{n}. {r['question']}**")
                st.write(f"Your answer: {r['your_answer'] or 'none'}")
                if r["score"] != 1 or r["type"] == "short":
                    st.write(f"Reference answer: {r['answer']}")
                if r["feedback"]:
                    st.write(r["feedback"])
                if r["explanation"]:
                    st.caption(r["explanation"])
                source_popover(quiz["course_id"], r["source"], r["page"], r["quote"], key=f"r{n}")
        if any(r["score"] is not None and r["score"] < 1 for r in result["results"]):
            if st.button("Turn my mistakes into flashcards", type="primary"):
                if r := attempt(post, f"/attempts/{result['id']}/cards"):
                    st.success(f"{plural(r['added'], 'card')} added, due today." if r["added"] else "Already added.")
    if st.button("Back to quizzes", type="tertiary"):
        del S.quiz
        st.rerun()


def progress_page(course, _) -> None:
    import pandas as pd
    st.title("Progress")
    s = get("/stats")
    a, b, c = st.columns(3)
    a.metric("Cards", s["cards"])
    b.metric("Learned well", s["learned"], help="Cards whose next review is three weeks or more after the last one")
    c.metric("Day streak", s["streak"])

    def bars(rows, title):
        st.subheader(title)
        df = pd.DataFrame(rows)
        df["day"] = [f"{date.fromisoformat(d):%d %b}" for d in df["day"]]
        st.bar_chart(df, x="day", y="count", x_label="", y_label="Cards", height=220, sort=False)
    bars(s["reviews"], "Reviews, last 14 days")
    bars(s["forecast"], "Coming up, next 14 days")
    st.subheader("Quiz scores")
    if s["quizzes"]:
        st.dataframe([{"Date": q["day"], "Quiz": q["title"], "Course": q["course"], "Score": f"{q['score']:.0%}"}
                      for q in reversed(s["quizzes"])], hide_index=True, width="stretch")
    else:
        st.caption("Take a quiz and your scores will show up here.")
    st.caption(f"{plural(s['ai']['calls'], 'AI request')} so far, about ${s['ai']['cost_usd']:.3f}.")


PAGES = {"Today": today_page, "Notes": notes_page, "Ask": ask_page, "Quizzes": quiz_page, "Flashcards": cards_page,
         "Progress": progress_page}


def main() -> None:
    if "token" not in S:
        login_view()
        return
    courses = get("/courses")
    with st.sidebar:
        st.markdown("### Study assistant")
        course = None
        if courses:
            ids = [c["id"] for c in courses]
            if S.get("course_id") not in ids:
                S.course_id = ids[0]
            cid = st.selectbox("Course", ids, key="course_id", on_change=lambda: S.pop("quiz", None),
                               format_func=lambda i: next(c["name"] for c in courses if c["id"] == i))
            course = next(c for c in courses if c["id"] == cid)
            st.radio("Go to", list(PAGES), key="page", label_visibility="collapsed")
        with st.popover("New course", width="stretch"):
            name = st.text_input("Course name", max_chars=120)
            if st.button("Create", disabled=not name.strip()):
                if r := attempt(post, "/courses", {"name": name}):
                    S.next_course = r["id"]
                    st.rerun()
        if course:
            with st.popover("Delete this course", width="stretch"):
                st.write(f"Delete **{course['name']}** with all its notes, decks and quizzes?")
                if st.button("Delete for good"):
                    if attempt(delete, f"/courses/{course['id']}"):
                        st.rerun()
        st.divider()
        st.caption("Guest account, deleted after a day" if S.user["is_guest"] else S.user["email"])
        if st.button("Log out", type="tertiary"):
            attempt(post, "/auth/logout")
            S.clear()
            st.rerun()
    if course is None:
        st.title("Welcome")
        st.write("Create your first course in the sidebar, then add your lecture notes to it.")
        return
    if msg := S.pop("flash", None):
        st.success(msg)
    PAGES[S.page](course, courses)


if "next_course" in S:  # a widget's value can only be set before the widget is drawn
    S.course_id, S.page = S.pop("next_course"), "Notes"
try:
    main()
except ApiError as e:
    st.error(str(e))
