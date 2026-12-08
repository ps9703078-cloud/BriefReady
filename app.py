
"""BriefReady: authenticated app with per-user SQLite project storage.
Email OTP verification removed. Registration uses email and password directly.
Google OAuth remains optional through environment variables.
"""

from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse, urlencode
from pathlib import Path
from html import escape
import sqlite3
import os
import re
import json
import secrets
import hashlib
import hmac
import time
from urllib.request import Request, urlopen
from urllib.parse import urlencode as url_encode
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

from ai_processor import analyze_with_gemini, AIConfigurationError, AIAnalysisError

DB_PATH = ROOT / "briefready.db"
HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", 8000))
SESSION_DAYS = 7

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REDIRECT_URI = os.getenv(
    "GOOGLE_REDIRECT_URI",
    f"http://127.0.0.1:{PORT}/auth/google/callback"
)


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT,
            salt TEXT,
            verified INTEGER NOT NULL DEFAULT 0,
            google_sub TEXT UNIQUE,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            request TEXT NOT NULL,
            result_json TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
        );
        """)


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode(),
        bytes.fromhex(salt),
        240000
    ).hex()
    return digest, salt


def valid_email(email):
    return bool(re.fullmatch(
        r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+",
        email
    ))


def new_session(user_id):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()

    with db() as con:
        con.execute(
            "INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)",
            (
                token_hash,
                user_id,
                int(time.time()) + SESSION_DAYS * 86400
            )
        )

    return token


def get_user(handler):
    cookie = handler.headers.get("Cookie", "")
    token = ""

    for part in cookie.split(";"):
        if part.strip().startswith("br_session="):
            token = part.strip().split("=", 1)[1]

    if not token:
        return None

    token_hash = hashlib.sha256(token.encode()).hexdigest()

    with db() as con:
        row = con.execute(
            """
            SELECT users.*
            FROM sessions
            JOIN users ON users.id = sessions.user_id
            WHERE token_hash=? AND expires_at>?
            """,
            (token_hash, int(time.time()))
        ).fetchone()

    return dict(row) if row else None


def email_draft(result):
    qs = result.get("questions", [])

    lines = [
        "Dear Client,",
        "",
        "Thank you for sharing your project request. Before we begin, could you please clarify the following points?"
    ]

    if qs:
        lines += [
            "",
            *[
                f"{i}. {q['question']}"
                for i, q in enumerate(qs, 1)
            ]
        ]
    else:
        lines += [
            "",
            "Could you please confirm the project scope, expected deliverables, timeline and acceptance criteria?"
        ]

    lines += [
        "",
        "Once we have these details, we can prepare a clear project brief and plan.",
        "",
        "Best regards,",
        "Your Project Team"
    ]

    return "Clarifications Needed for Your Project", "\n".join(lines)


def render_auth(title, body, message=""):
    msg = (
        f'<div class="notice">{escape(message)}</div>'
        if message else ""
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} | BriefReady</title>
<link rel="stylesheet" href="/static/style.css">
</head>
<body>
<header class="topbar">
<a class="brand" href="/">Brief<span>Ready</span></a>
<span class="top-note">Your project clarity workspace</span>
</header>
<main class="auth-wrap">
<section class="auth-card">
<div class="eyebrow">BRIEFREADY ACCOUNT</div>
<h1>{escape(title)}</h1>
{msg}
{body}
</section>
</main>
<footer>
<strong>BriefReady</strong>
<span>Keep project requirements clear and organised</span>
</footer>
</body>
</html>"""


def login_page(message=""):
    body = """
<form method="post" action="/login">
<label>Email address</label>
<input type="email" name="email" required autocomplete="email"
placeholder="you@example.com">

<label>Password</label>
<input type="password" name="password" required
autocomplete="current-password" placeholder="Your password">

<button type="submit" class="wide-btn">Log in</button>
</form>

<div class="auth-links">
<a href="/register">Create an account</a>
</div>
"""

    if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET:
        body += """
<a class="google-btn" href="/auth/google">Continue with Google</a>
"""
    else:
        body += """
<p class="muted small">
Google sign-in becomes active after you add your Google OAuth credentials.
</p>
"""

    return render_auth("Welcome back", body, message)


def register_page(message=""):
    body = """
<form method="post" action="/register">

<label>Email address</label>
<input type="email" name="email" required
autocomplete="email" placeholder="you@example.com">

<label>Create password</label>
<input type="password" name="password" required minlength="8"
autocomplete="new-password" placeholder="At least 8 characters">

<button type="submit" class="wide-btn">Create account</button>

</form>

<div class="auth-links">
<a href="/login">Already have an account? Log in</a>
</div>
"""

    return render_auth("Create your account", body, message)


def render_results(data, project_id=None):
    out = [
        '<section class="results">',
        '<div class="results-title"><div>',
        '<div class="step">02 / REVIEW</div>',
        '<h2>Your structured project review</h2>',
        '</div><span class="chip">Saved to your account</span></div>',
        '<div class="grid">'
    ]

    out.append(
        '<article class="result-card"><h3>Original request</h3>'
        '<div class="original">' +
        escape(data["original"]) +
        '</div></article>'
    )

    out.append(
        '<article class="result-card"><h3>Extracted requirements</h3>'
    )

    if data["extracted"]:
        for item in data["extracted"]:
            out.append(
                f'<div class="row-item">'
                f'<span class="status confirmed">{escape(item["kind"])}</span>'
                f'<strong>{escape(item["item"])}</strong>'
                f'<span class="quote">“{escape(item["phrase"])}”</span>'
                f'</div>'
            )
    else:
        out.append(
            '<p class="muted">No explicit deliverables or constraints were detected. Review manually.</p>'
        )

    out.append('</article>')

    out.append(
        '<article class="result-card full">'
        '<h3>Confirmed, unclear and missing</h3>'
    )

    for row in data["classifications"]:
        cls = row["status"].lower()

        out.append(
            f'<div class="row-item">'
            f'<span class="status {cls}">{escape(row["status"])}</span>'
            f'<strong>{escape(row["item"])}</strong>'
            f'<span><span class="quote">“{escape(row["phrase"])}”</span>'
            f'<br><span class="muted">{escape(row["note"])}</span></span>'
            f'</div>'
        )

    out.append('</article>')

    out.append(
        '<article class="result-card">'
        '<h3>Vague terms and missing decisions</h3>'
    )

    if data["vague"]:
        for v in data["vague"]:
            out.append(
                f'<div class="vague-item">'
                f'<strong>{escape(v["term"])}</strong>'
                f'<p>{escape(v["reason"])}</p>'
                f'</div>'
            )
    else:
        out.append(
            '<p class="muted">No configured vague terms detected. Human review is still recommended.</p>'
        )

    out.append(
        '<p class="muted"><strong>Open decisions:</strong> '
        'page count, content owner, approval process and definition of done.</p>'
        '</article>'
    )

    out.append(
        '<article class="result-card">'
        '<h3>Editable project brief</h3>'
        '<p class="muted">Review and edit these fields before sharing.</p>'
    )

    for label, value in data["brief"]:
        out.append(
            f'<div class="brief-field">'
            f'<label>{escape(label)}</label>'
            f'<textarea rows="2">{escape(value)}</textarea>'
            f'</div>'
        )

    out.append('</article>')

    out.append(
        '<article class="result-card">'
        '<h3>Deliverables checklist</h3>'
        '<ul class="checklist">'
    )

    for item in data["checklist"]:
        todo = (
            '<span class="todo">To be confirmed</span>'
            if item["status"] != "Confirmed"
            else '<span class="todo">Confirmed</span>'
        )

        out.append(
            f'<li><input type="checkbox"> '
            f'<span>{escape(item["label"])}</span>{todo}</li>'
        )

    out.append('</ul></article>')

    subject, body = email_draft(data)

    out.append(
        '<article class="result-card full">'
        '<h3>Client email draft</h3>'
        '<p class="muted">Copy this email and send it to your client using your email app.</p>'
    )

    out.append(
        f'<div class="brief-field"><label>Subject</label>'
        f'<textarea rows="1">{escape(subject)}</textarea></div>'
    )

    out.append(
        f'<div class="brief-field"><label>Email message</label>'
        f'<textarea rows="10">{escape(body)}</textarea></div>'
    )

    out.append(
        '<p class="copy-hint">Select the subject or message and press Ctrl+C to copy. '
        'This app prepares the email; it does not send it automatically.</p>'
        '</article>'
    )

    out.append('</div></section>')

    return ''.join(out)


def dashboard_page(user, content="", request_text=""):
    with db() as con:
        projects = con.execute(
            "SELECT id,title,created_at FROM projects "
            "WHERE user_id=? ORDER BY id DESC",
            (user["id"],)
        ).fetchall()

    rows = ''.join(
        f'<li><a href="/project?id={p["id"]}">'
        f'{escape(p["title"])}</a>'
        f'<span>{escape(p["created_at"])}</span></li>'
        for p in projects
    )

    if not rows:
        rows = (
            '<li class="muted">No saved projects yet. '
            'Paste your first client message above to get started.</li>'
        )

    template = (
        ROOT / "templates" / "index.html"
    ).read_text(encoding="utf-8")

    template = template.replace(
        "{{ user_email }}", escape(user["email"])
    )
    template = template.replace(
        "{{ saved_projects }}", rows
    )
    template = template.replace(
        "{{ request }}", escape(request_text)
    )
    template = template.replace(
        "{{ results }}", content
    )

    return template


class Handler(BaseHTTPRequestHandler):

    def send_content(
        self,
        content,
        content_type="text/html; charset=utf-8",
        status=200,
        cookie=None
    ):
        body = content.encode("utf-8")

        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "form-action 'self'; base-uri 'self'; frame-ancestors 'none'"
        )

        if cookie:
            self.send_header("Set-Cookie", cookie)

        self.end_headers()
        self.wfile.write(body)

    def redirect(self, path, cookie=None):
        self.send_response(303)
        self.send_header("Location", path)

        if cookie:
            self.send_header("Set-Cookie", cookie)

        self.send_header("Content-Length", "0")
        self.end_headers()

    def form(self):
        length = int(self.headers.get("Content-Length", "0"))

        if length > 150000:
            raise ValueError("Submitted form is too large.")

        raw = self.rfile.read(length).decode(
            "utf-8", "replace"
        )

        return parse_qs(raw, keep_blank_values=True)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/static/style.css":
            self.send_content(
                (ROOT / "static" / "style.css").read_text(
                    encoding="utf-8"
                ),
                "text/css; charset=utf-8"
            )
            return

        if path == "/":
            user = get_user(self)

            if user:
                self.send_content(dashboard_page(user))
                return

            self.send_content(
                login_page("Please log in to use BriefReady.")
            )
            return

        if path == "/login":
            self.send_content(login_page())
            return

        if path == "/register":
            self.send_content(register_page())
            return

        if path == "/logout":
            cookie = self.headers.get("Cookie", "")
            token = ""

            for part in cookie.split(";"):
                if part.strip().startswith("br_session="):
                    token = part.strip().split("=", 1)[1]

            if token:
                with db() as con:
                    con.execute(
                        "DELETE FROM sessions WHERE token_hash=?",
                        (hashlib.sha256(token.encode()).hexdigest(),)
                    )

            self.redirect(
                "/login",
                "br_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
            )
            return

        if path == "/project":
            user = get_user(self)

            if not user:
                self.redirect("/login")
                return

            try:
                pid = int(
                    parse_qs(parsed.query).get("id", ["0"])[0]
                )
            except ValueError:
                pid = 0

            with db() as con:
                project = con.execute(
                    "SELECT * FROM projects WHERE id=? AND user_id=?",
                    (pid, user["id"])
                ).fetchone()

            if not project:
                self.send_content(
                    dashboard_page(
                        user,
                        '<div class="notice">Project not found.</div>'
                    ),
                    status=404
                )
                return

            result = json.loads(project["result_json"])

            content = (
                '<section class="panel">'
                '<a href="/">← Back to dashboard</a>'
                '<h2>' + escape(project["title"]) + '</h2>'
                '</section>'
                + render_results(result, project["id"])
            )

            self.send_content(dashboard_page(user, content))
            return

        if path == "/auth/google":
            self.google_start()
            return

        if path == "/auth/google/callback":
            self.google_callback(parsed.query)
            return

        self.send_content("Not found", status=404)

    def do_POST(self):
        path = urlparse(self.path).path

        try:
            form = self.form()
        except ValueError as e:
            self.send_content(str(e), status=413)
            return

        # DIRECT REGISTRATION - NO EMAIL OTP
        if path == "/register":
            email = form.get("email", [""])[0].strip().lower()
            password = form.get("password", [""])[0]

            if not valid_email(email) or len(password) < 8:
                self.send_content(
                    register_page(
                        "Enter a valid email and a password of at least 8 characters."
                    ),
                    status=400
                )
                return

            ph, salt = hash_password(password)

            try:
                with db() as con:
                    exists = con.execute(
                        "SELECT id FROM users WHERE email=?",
                        (email,)
                    ).fetchone()

                    if exists:
                        self.send_content(
                            register_page(
                                "An account already exists. Please log in."
                            ),
                            status=409
                        )
                        return

                    con.execute(
                        """
                        INSERT INTO users
                        (email,password_hash,salt,verified)
                        VALUES(?,?,?,1)
                        """,
                        (email, ph, salt)
                    )

                    user = con.execute(
                        "SELECT * FROM users WHERE email=?",
                        (email,)
                    ).fetchone()

                token = new_session(user["id"])

                self.redirect(
                    "/",
                    f"br_session={token}; HttpOnly; SameSite=Lax; "
                    f"Path=/; Max-Age={SESSION_DAYS*86400}"
                )
                return

            except sqlite3.IntegrityError:
                self.send_content(
                    register_page(
                        "Account already exists. Please log in."
                    ),
                    status=409
                )
                return

        # LOGIN - EMAIL AND PASSWORD
        if path == "/login":
            email = form.get("email", [""])[0].strip().lower()
            password = form.get("password", [""])[0]

            with db() as con:
                user = con.execute(
                    "SELECT * FROM users WHERE email=?",
                    (email,)
                ).fetchone()

            if not user or not user["password_hash"] or not user["salt"]:
                self.send_content(
                    login_page("Email/password did not match."),
                    status=401
                )
                return

            digest, _ = hash_password(
                password,
                user["salt"]
            )

            if not hmac.compare_digest(
                digest,
                user["password_hash"]
            ):
                self.send_content(
                    login_page("Email/password did not match."),
                    status=401
                )
                return

            token = new_session(user["id"])

            self.redirect(
                "/",
                f"br_session={token}; HttpOnly; SameSite=Lax; "
                f"Path=/; Max-Age={SESSION_DAYS*86400}"
            )
            return

        # GEMINI PROJECT REVIEW
        if path == "/review":
            user = get_user(self)

            if not user:
                self.redirect("/login")
                return

            request_text = form.get("request", [""])[0]

            try:
                result = analyze_with_gemini(request_text)

                title = (
                    " ".join(request_text.split())[:65]
                    or "Untitled project"
                )

                with db() as con:
                    cur = con.execute(
                        """
                        INSERT INTO projects
                        (user_id,title,request,result_json)
                        VALUES(?,?,?,?)
                        """,
                        (
                            user["id"],
                            title,
                            request_text,
                            json.dumps(result, ensure_ascii=False)
                        )
                    )

                    pid = cur.lastrowid

                self.send_content(
                    dashboard_page(
                        user,
                        render_results(result, pid)
                    )
                )

            except (
                ValueError,
                AIConfigurationError,
                AIAnalysisError
            ) as exc:
                self.send_content(
                    dashboard_page(
                        user,
                        f'<div class="notice">{escape(str(exc))}</div>',
                        request_text
                    ),
                    status=400
                )

            return

        self.send_content("Not found", status=404)

    def google_start(self):
        if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET):
            self.send_content(
                login_page(
                    "Google sign-in is not configured. Follow the README setup steps."
                ),
                status=503
            )
            return

        state = secrets.token_urlsafe(24)

        params = {
            "client_id": GOOGLE_CLIENT_ID,
            "redirect_uri": GOOGLE_REDIRECT_URI,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "prompt": "select_account"
        }

        self.redirect(
            "https://accounts.google.com/o/oauth2/v2/auth?"
            + urlencode(params),
            f"br_oauth_state={state}; HttpOnly; SameSite=Lax; "
            "Path=/; Max-Age=600"
        )

    def google_callback(self, query):
        if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET):
            self.redirect("/login")
            return

        args = parse_qs(query)
        state = args.get("state", [""])[0]
        code = args.get("code", [""])[0]

        cookie = self.headers.get("Cookie", "")
        expected = ""

        for part in cookie.split(";"):
            if part.strip().startswith("br_oauth_state="):
                expected = part.strip().split("=", 1)[1]

        if (
            not state
            or not expected
            or not hmac.compare_digest(state, expected)
            or not code
        ):
            self.send_content(
                login_page(
                    "Google sign-in could not be verified. Please try again."
                ),
                status=400
            )
            return

        try:
            payload = url_encode({
                "code": code,
                "client_id": GOOGLE_CLIENT_ID,
                "client_secret": GOOGLE_CLIENT_SECRET,
                "redirect_uri": GOOGLE_REDIRECT_URI,
                "grant_type": "authorization_code"
            }).encode()

            req = Request(
                "https://oauth2.googleapis.com/token",
                data=payload,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded"
                }
            )

            token_data = json.loads(
                urlopen(req, timeout=20).read().decode()
            )

            token_info = json.loads(
                urlopen(
                    "https://oauth2.googleapis.com/tokeninfo?id_token="
                    + token_data["id_token"],
                    timeout=20
                ).read().decode()
            )

            if (
                token_info.get("aud") != GOOGLE_CLIENT_ID
                or token_info.get("email_verified") not in (True, "true")
            ):
                raise ValueError(
                    "Google did not return a verified email for this account."
                )

            email = token_info["email"].lower()
            sub = token_info["sub"]

            with db() as con:
                user = con.execute(
                    "SELECT * FROM users WHERE google_sub=? OR email=?",
                    (sub, email)
                ).fetchone()

                if user:
                    con.execute(
                        "UPDATE users SET google_sub=?,verified=1 WHERE id=?",
                        (sub, user["id"])
                    )

                    user = con.execute(
                        "SELECT * FROM users WHERE id=?",
                        (user["id"],)
                    ).fetchone()

                else:
                    con.execute(
                        """
                        INSERT INTO users(email,verified,google_sub)
                        VALUES(?,1,?)
                        """,
                        (email, sub)
                    )

                    user = con.execute(
                        "SELECT * FROM users WHERE google_sub=?",
                        (sub,)
                    ).fetchone()

            token = new_session(user["id"])

            self.redirect(
                "/",
                f"br_session={token}; HttpOnly; SameSite=Lax; "
                f"Path=/; Max-Age={SESSION_DAYS*86400}"
            )

        except Exception as e:
            self.send_content(
                login_page("Google sign-in failed: " + str(e)),
                status=400
            )

    def log_message(self, fmt, *args):
        print(
            "%s - %s" %
            (self.address_string(), fmt % args)
        )


if __name__ == "__main__":
    init_db()

    server = HTTPServer((HOST, PORT), Handler)

    print(f"BriefReady running at http://{HOST}:{PORT}")
    print("Press Ctrl+C to stop.")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBriefReady stopped.")
        server.server_close()
