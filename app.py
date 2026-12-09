import os
import json
import sqlite3
from functools import wraps
from datetime import datetime
from flask import Flask, render_template, request, jsonify, session, redirect, url_for, flash
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv

load_dotenv()
app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "change-this-development-secret")
DB_PATH = os.path.join(os.path.dirname(__file__), "tutor.db")

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS quiz_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            topic TEXT NOT NULL,
            score INTEGER NOT NULL,
            total INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        );
        """)

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({"error": "Please log in first."}), 401
        return fn(*args, **kwargs)
    return wrapper

def tutor_answer(question, subject="General", level="Beginner"):
    """Use OpenAI when configured; otherwise return a clearly-labelled demo response."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if api_key:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=api_key)
            response = client.chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                messages=[
                    {"role": "system", "content": (
                        "You are a patient educational tutor. Explain accurately in clear, "
                        "age-appropriate language. Use headings and examples when useful. "
                        "If uncertain, say so. Encourage learning rather than simply doing "
                        "graded work for the student."
                    )},
                    {"role": "user", "content": f"Subject: {subject}. Level: {level}. Question: {question}"}
                ],
                temperature=0.5
            )
            return response.choices[0].message.content.strip()
        except Exception as exc:
            app.logger.exception("AI provider error")
            return "I couldn't reach the AI service right now. Please check your API key and internet connection, then try again. (Technical detail: " + str(exc)[:180] + ")"

    return (
        " **Demo tutor response**\n\n"
        f"You asked about **{question}** in **{subject}**.\n\n"
        "This project is running without a live AI API key, so this is a sample response "
        "rather than an AI-generated answer. Add your key to the `.env` file to enable "
        "real AI explanations.\n\n"
        "**How to study this topic:**\n"
        "1. Identify the main definition or idea.\n"
        "2. Break it into smaller parts.\n"
        "3. Work through one example.\n"
        "4. Try explaining it in your own words."
    )

def generate_quiz(topic, count=5):
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if api_key:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=api_key)
            prompt = (
                f"Create {count} multiple-choice educational questions about {topic}. "
                "Return ONLY valid JSON: {\"questions\":["
                "{\"question\":\"...\",\"options\":[\"A...\",\"B...\",\"C...\",\"D...\"],"
                "\"answer\":0,\"explanation\":\"...\"}]}. "
                "The answer must be the zero-based index of the correct option."
            )
            response = client.chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                messages=[{"role":"user","content":prompt}],
                response_format={"type":"json_object"},
                temperature=0.4
            )
            data = json.loads(response.choices[0].message.content)
            questions = data.get("questions", [])
            if questions:
                return questions[:count]
        except Exception:
            app.logger.exception("Quiz generation error")

    # Offline demonstration quiz. It is intentionally generic and labelled in the UI.
    return [
        {"question": f"What is a good first step when learning {topic}?",
         "options": ["Memorize everything immediately", "Understand the basic concepts",
                     "Skip the introduction", "Avoid practice"],
         "answer": 1, "explanation": "Start by understanding the basic concepts."},
        {"question": "Which habit helps check your understanding?",
         "options": ["Practising questions", "Never reviewing", "Only guessing", "Skipping examples"],
         "answer": 0, "explanation": "Practice helps you apply and check what you learned."},
        {"question": "What should you do when a concept is unclear?",
         "options": ["Give up", "Break it into smaller parts and ask questions",
                     "Ignore it", "Learn unrelated topics"],
         "answer": 1, "explanation": "Smaller steps and specific questions make learning easier."},
        {"question": "Why are examples useful?",
         "options": ["They replace all learning", "They connect ideas to applications",
                     "They make topics impossible", "They are never needed"],
         "answer": 1, "explanation": "Examples show how an idea can be applied."},
        {"question": "What is a useful revision method?",
         "options": ["Review key points and test yourself", "Avoid the topic",
                     "Read once only", "Study without breaks"],
         "answer": 0, "explanation": "Reviewing and self-testing support recall."}
    ][:count]

@app.route("/")
def index():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))
    return render_template("index.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("auth.html", mode="register")
    data = request.get_json(silent=True) or request.form
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    if not name or not email or len(password) < 8:
        return jsonify({"error": "Enter your name, a valid email, and a password with at least 8 characters."}), 400
    try:
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO users(name,email,password_hash,created_at) VALUES(?,?,?,?)",
                (name, email, generate_password_hash(password), datetime.utcnow().isoformat())
            )
            session["user_id"] = cur.lastrowid
            session["user_name"] = name
        return jsonify({"ok": True, "redirect": url_for("dashboard")})
    except sqlite3.IntegrityError:
        return jsonify({"error": "An account with this email already exists."}), 409

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("auth.html", mode="login")
    data = request.get_json(silent=True) or request.form
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    with db() as conn:
        user = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Incorrect email or password."}), 401
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    return jsonify({"ok": True, "redirect": url_for("dashboard")})

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.route("/dashboard")
def dashboard():
    if not session.get("user_id"):
        return redirect(url_for("login"))
    return render_template("dashboard.html", user_name=session.get("user_name", "Student"))

@app.route("/api/chat", methods=["GET"])
@login_required
def chat_history():
    with db() as conn:
        rows = conn.execute(
            "SELECT role,content,created_at FROM messages WHERE user_id=? ORDER BY id DESC LIMIT 40",
            (session["user_id"],)
        ).fetchall()
    return jsonify({"messages": [dict(r) for r in reversed(rows)]})

@app.route("/api/chat", methods=["POST"])
@login_required
def chat():
    data = request.get_json(silent=True) or {}
    question = (data.get("question") or "").strip()
    subject = (data.get("subject") or "General").strip()[:80]
    level = (data.get("level") or "Beginner").strip()[:40]
    if not question:
        return jsonify({"error": "Please enter a question."}), 400
    if len(question) > 3000:
        return jsonify({"error": "Please keep your question under 3,000 characters."}), 400
    answer = tutor_answer(question, subject, level)
    now = datetime.utcnow().isoformat()
    with db() as conn:
        conn.execute("INSERT INTO messages(user_id,role,content,created_at) VALUES(?,?,?,?)",
                     (session["user_id"], "user", question, now))
        conn.execute("INSERT INTO messages(user_id,role,content,created_at) VALUES(?,?,?,?)",
                     (session["user_id"], "assistant", answer, now))
    return jsonify({"answer": answer})

@app.route("/api/quiz", methods=["POST"])
@login_required
def quiz():
    data = request.get_json(silent=True) or {}
    topic = (data.get("topic") or "").strip()
    if not topic:
        return jsonify({"error": "Enter a subject or topic."}), 400
    questions = generate_quiz(topic, 5)
    # Do not send correct answers to the browser until the quiz is submitted.
    public_questions = [{"question": q["question"], "options": q["options"]} for q in questions]
    session["current_quiz"] = {"topic": topic, "questions": questions}
    return jsonify({"topic": topic, "questions": public_questions,
                    "demo": not bool(os.getenv("OPENAI_API_KEY", "").strip())})

@app.route("/api/quiz/submit", methods=["POST"])
@login_required
def submit_quiz():
    data = request.get_json(silent=True) or {}
    quiz_data = session.get("current_quiz")
    if not quiz_data:
        return jsonify({"error": "Generate a quiz first."}), 400
    answers = data.get("answers", [])
    questions = quiz_data["questions"]
    score = sum(1 for i, q in enumerate(questions)
                if i < len(answers) and answers[i] == q["answer"])
    with db() as conn:
        conn.execute("INSERT INTO quiz_results(user_id,topic,score,total,created_at) VALUES(?,?,?,?,?)",
                     (session["user_id"], quiz_data["topic"], score, len(questions), datetime.utcnow().isoformat()))
    explanations = [{"question": q["question"], "correct": q["answer"],
                     "explanation": q.get("explanation", "")} for q in questions]
    session.pop("current_quiz", None)
    return jsonify({"score": score, "total": len(questions), "explanations": explanations})

@app.route("/api/progress")
@login_required
def progress():
    uid = session["user_id"]
    with db() as conn:
        quizzes = conn.execute(
            "SELECT topic,score,total,created_at FROM quiz_results WHERE user_id=? ORDER BY id DESC LIMIT 10",
            (uid,)
        ).fetchall()
        message_count = conn.execute("SELECT COUNT(*) FROM messages WHERE user_id=?", (uid,)).fetchone()[0]
    return jsonify({"quizzes": [dict(q) for q in quizzes], "message_count": message_count})

@app.route("/api/feedback", methods=["POST"])
@login_required
def save_feedback():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    if not message:
        return jsonify({"error": "Please enter feedback."}), 400
    with db() as conn:
        conn.execute("INSERT INTO feedback(user_id,message,created_at) VALUES(?,?,?)",
                     (session["user_id"], message[:1500], datetime.utcnow().isoformat()))
    return jsonify({"ok": True, "message": "Thank you for your feedback!"})

@app.errorhandler(404)
def not_found(_):
    return jsonify({"error": "Page not found."}), 404

if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="127.0.0.1", port=5000)
