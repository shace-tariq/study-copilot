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

st.set_page_config(page_title="Study assistant", page_icon=":material/menu_book:", layout="centered")
S = st.session_state

st.markdown("""<style>
[data-testid=stSidebar] [role=radiogroup]{gap:.15rem;width:100%}
[data-testid=stSidebar] [role=radiogroup] label{width:100%;padding:.45rem .7rem;border-radius:.5rem;cursor:pointer}
[data-testid=stSidebar] [role=radiogroup] label:hover{background:#dfe6de}
[data-testid=stSidebar] [role=radiogroup] label:has(input:checked){background:#1f6f78}
[data-testid=stSidebar] [role=radiogroup] label:has(input:checked) *{color:#fff}
[data-testid=stSidebar] [role=radiogroup] label:has(input:focus-visible){outline:2px solid #c9772b}
[data-testid=stSidebar] [role=radiogroup]>div{width:100%}
[data-testid=stSidebar] [role=radiogroup] label>div>div:first-child:not(:has(p)){display:none}
[data-testid=stMainBlockContainer]{padding-top:3.2rem}
.hero{font-family:"Source Serif",Georgia,serif;font-size:clamp(2.1rem,5vw,3.1rem);line-height:1.1;font-weight:700;
  margin:0 0 .9rem;max-width:20ch;color:#1d2a2c}
.lede{font-size:1.12rem;line-height:1.6;max-width:56ch;color:#3c4b4d;margin-bottom:.6rem}
.sample{background:#fff;border:1px solid #d5dbd3;border-radius:.6rem;padding:1.2rem 1.4rem;color:#1d2a2c;
  line-height:1.6}
.sample .q{font-weight:600;margin-bottom:.35rem}
.sample .src{margin-top:.9rem;padding-top:.8rem;border-top:1px solid #d5dbd3;font-size:.92rem;color:#3c4b4d}
.sample mark{background:#ffe9a8;color:#1d2a2c;padding:.05rem .15rem}
.cite{color:#1f6f78;font-weight:600;white-space:nowrap}
.opt{padding:.35rem .7rem;border-radius:.4rem;margin:.2rem 0;color:#1d2a2c}
.opt.right{background:#dcefe3}.opt.wrong{background:#f8dfd8}
.card-face{border:1px solid #d5dbd3;border-left:5px solid #1f6f78;background:#fff;border-radius:.5rem;
  padding:2rem 1.6rem;font-size:1.25rem;line-height:1.5;min-height:7rem;margin-bottom:.8rem;
  color:#1d2a2c;overflow-wrap:anywhere}
.card-face.back{border-left-color:#c9772b;font-size:1.1rem}
</style>""", unsafe_allow_html=True)


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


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


@st.dialog("From your notes", width="large")
def page_dialog(course_id: int, source: str, page: int, quote: str) -> None:
    st.caption(f"{source}, page {page}")
    try:
        got = get(f"/courses/{course_id}/page", source=source, page=page, quote=quote)
    except ApiError as e:
        st.info(str(e))
        return
    if isinstance(got, bytes):
        st.image(got, width="stretch")
        return
    text = html.escape(got["text"])
    if quote:
        text = text.replace(html.escape(quote), f"<mark>{html.escape(quote)}</mark>")
    st.markdown(f"<div class='sample'>{text}</div>", unsafe_allow_html=True)


def source_button(course_id: int, source: str, page: int, quote: str = "", key: str = "") -> None:
    """Opens the cited page with the supporting sentence highlighted."""
    if source and st.button(f"{source}, p. {page}", icon=":material/find_in_page:", key=f"pg-{key}-{source}-{page}",
                            help="See the page"):
        page_dialog(course_id, source, page, quote)


# ---------- login ----------

def sign_in(result: dict) -> None:
    S.token, S.user = result["token"], result["user"]
    st.rerun()


def login_view() -> None:
    st.markdown("<div class='hero'>Turn lecture notes into answers you can check</div>"
                "<div class='lede'>Upload your notes and ask anything. Every answer opens the page it came from. "
                "Then test yourself with quizzes, and review flashcards on the day you'd start to forget them.</div>",
                unsafe_allow_html=True)
    if st.button("Try it with a sample course", type="primary", icon=":material/play_arrow:"):
        if r := attempt(post, "/auth/demo", {"timezone": tz()}, spinner="Setting up your sample course..."):
            sign_in(r)
    st.caption("No sign-up. You get a private guest account that is deleted after a day.")
    st.markdown("""<div class='sample' role='img' aria-label='Example of an answer with its source'>
<div class='q'>What happens if the learning rate is too high?</div>
The loss jumps around or even grows instead of settling. <span class='cite'>intro_to_ml.pdf, p. 4</span>
<div class='src'>The size of the step is set by the learning rate. <mark>If the learning rate is too high, the loss
jumps around or even grows.</mark> If it is too low, training is stable but painfully slow.</div></div>""",
                unsafe_allow_html=True)
    st.write("")
    for col, icon, title, text in zip(st.columns(3), ["fact_check", "quiz", "event_repeat"],
                                      ["Answers with proof", "Quizzes that hold up", "Reviews on schedule"],
                                      ["If your notes don't cover it, the app says so instead of guessing.",
                                       "A question is only kept if its source sentence is really in your notes.",
                                       "Spaced repetition decides which cards you see today."]):
        col.markdown(f":material/{icon}: **{title}**  \n{text}")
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

def go(page: str, **state) -> None:
    S.page = page
    for k, v in state.items():
        S[k] = v


def first_steps(course) -> None:
    """What to try in the demo, in the order that shows the app best."""
    with st.container(border=True):
        st.markdown("**New here? Three things to try**")
        a, b, c = st.columns(3)
        a.button("Ask the notes", icon=":material/chat:", width="stretch", on_click=go, args=("Ask",))
        b.button("Take the quiz", icon=":material/quiz:", width="stretch", on_click=go, args=("Quizzes",))
        c.button("Review cards", icon=":material/style:", width="stretch",
                 on_click=lambda: start_review(course["id"]))
        st.caption("This course is made-up lecture notes. You can upload your own PDF under Notes.")


def today_page(course, courses) -> None:
    st.title("Today")
    if S.user["is_guest"]:
        first_steps(course)
    s = get("/stats")  # after the first steps, so a visitor has something to click while it loads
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
            left, right = st.columns([5, 1], vertical_alignment="center")
            right.button("Open", key=f"open-{c['id']}", width="stretch", on_click=go, args=("Notes",),
                         kwargs={"course_id": c["id"]})
            left.markdown(f"**{c['name']}**")
            left.caption(f"{plural(c['documents'], 'note')} · {plural(c['decks'], 'deck')} · "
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


AVATARS = {"user": ":material/person:", "assistant": ":material/menu_book:"}
SAMPLE_QUESTIONS = ["What happens if the learning rate is too high?",
                    "Should a cancer test favour precision or recall?",
                    "Who invented the random forest?"]


def ask_page(course, _) -> None:
    st.title("Ask your notes")
    cid = course["id"]
    chat = S.setdefault(f"chat-{cid}", [])
    if not course["documents"]:
        st.info("Add notes to this course first.")
        return
    picked = None
    if not chat:
        st.caption("Every answer points to a page. If your notes don't cover it, you'll be told so.")
        if S.user["is_guest"] and course["name"] == "Intro to Machine Learning":
            st.markdown("**Try one of these.** The last one isn't in the notes.")
            for sample in SAMPLE_QUESTIONS:
                if st.button(sample, key=f"sq-{sample}", icon=":material/arrow_forward:"):
                    picked = sample
    for i, m in enumerate(chat):
        with st.chat_message(m["role"], avatar=AVATARS[m["role"]]):
            st.markdown(m["content"])
            for c in m.get("citations", []):
                source_button(cid, c["source"], c["page"], c["quote"], key=f"a{i}")
    if q := (st.chat_input("Ask about your notes") or picked):
        with st.chat_message("user", avatar=AVATARS["user"]):
            st.markdown(q)
        history = [{"role": m["role"], "content": m["content"]} for m in chat[-4:]]
        with st.chat_message("assistant", avatar=AVATARS["assistant"]):
            r = attempt(post, f"/courses/{cid}/ask", {"question": q, "history": history}, spinner="Reading...")
        if r:
            chat += [{"role": "user", "content": q},
                     {"role": "assistant", "content": r["answer"], "citations": r["citations"]}]
            st.rerun()


def start_review(course_id) -> None:
    S.review = {"cards": get("/review", **({"course_id": course_id} if course_id else {})), "done": 0, "show": False}
    S.page = "Flashcards"


def days_label(n: int) -> str:
    return plural(n, "day") if n < 31 else plural(round(n / 30), "month")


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
                        card["next_days"] = dict.fromkeys(card["next_days"], 1)  # practice won't move it past tomorrow
                        r["cards"].append(card)  # practise again at the end of this session
                    else:
                        r["done"] += 1
                    st.rerun()
        # JSON turns the number keys into strings. Hard, Good and Easy share this gap: SM-2 lets them change later ones.
        days = card["next_days"]["4"]
        st.caption("Next review: " + ("tomorrow, whichever you pick." if days == 1 else
                                      f"tomorrow if you forgot, otherwise in {days_label(days)}."))
        source_button(card["course_id"], card["source"], card["page"], card["quote"], key=f"c{card['id']}")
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
                    S.to_top = True
                    st.rerun()
    else:
        if S.pop("to_top", False):  # the submit button is at the bottom, the score at the top
            st.html("<script>document.querySelector('[data-testid=stMain]').scrollTo(0, 0)</script>",
                    unsafe_allow_javascript=True)
        got = sum(r["score"] == 1 for r in result["results"])
        a, b = st.columns(2)
        a.metric("Score", "–" if result["score"] is None else f"{result['score']:.0%}")
        b.metric("Fully correct", f"{got} of {len(result['results'])}")
        if result["ungraded"]:
            st.caption(f"{plural(result['ungraded'], 'written answer')} could not be graded and doesn't count.")
        for n, r in enumerate(result["results"], 1):
            mark = {1.0: ":green[:material/check_circle:]", 0.5: ":orange[:material/contrast:]",
                    0.0: ":red[:material/cancel:]", None: ":gray[:material/help:]"}[r["score"]]
            with st.container(border=True):
                st.markdown(f"{mark} **{n}. {r['question']}**")
                if r["type"] == "mcq":
                    rows = [(r["answer"], "right", "Correct answer")]
                    if r["score"] != 1:
                        rows.insert(0, (r["your_answer"] or "No answer", "wrong", "Your answer"))
                    st.markdown("".join(f"<div class='opt {cls}'>{who}: {html.escape(text)}</div>"
                                        for text, cls, who in rows), unsafe_allow_html=True)
                else:
                    st.write(f"Your answer: {r['your_answer'] or 'none'}")
                    st.write(f"Reference answer: {r['answer']}")
                if r["feedback"]:
                    st.write(r["feedback"])
                if r["explanation"]:
                    st.caption(r["explanation"])
                source_button(quiz["course_id"], r["source"], r["page"], r["quote"], key=f"r{n}")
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


ICONS = {"Today": "today", "Notes": "description", "Ask": "chat", "Quizzes": "quiz", "Flashcards": "style",
         "Progress": "monitoring"}
REPO = "https://github.com/shace-tariq/study-copilot"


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
            st.radio("Go to", list(PAGES), key="page", label_visibility="collapsed",
                     format_func=lambda p: f":material/{ICONS[p]}: {p}",
                 on_change=lambda: S.update(close_menu=True, nav_count=S.get("nav_count", 0) + 1))
        if S.pop("close_menu", False):  # on a phone the open menu covers the page just picked
            # The number makes each script different: an unchanged one is not run again.
            st.html(f"<script>/* {S.nav_count} */ if (innerWidth < 768) document.querySelector("
                    "'[data-testid=stSidebarCollapseButton] button')?.click()</script>", unsafe_allow_javascript=True)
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
        st.caption(f"[Source code]({REPO})")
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
