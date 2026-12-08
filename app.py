"""BriefReady: authenticated local prototype with per-user SQLite project storage.
Uses Python standard library only. Optional real email verification and Google OAuth
are enabled through environment variables; see README.md.
"""
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse, urlencode
from pathlib import Path
from html import escape
import sqlite3, os, re, json, secrets, hashlib, hmac, time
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
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", f"http://127.0.0.1:{PORT}/auth/google/callback")
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
RESEND_FROM_EMAIL = os.getenv("RESEND_FROM_EMAIL", "")


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.executescript('''
        CREATE TABLE IF NOT EXISTS users (
          id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL,
          password_hash TEXT, salt TEXT, verified INTEGER NOT NULL DEFAULT 0,
          google_sub TEXT UNIQUE, created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS sessions (
          token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL,
          expires_at INTEGER NOT NULL, FOREIGN KEY(user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS email_codes (
          email TEXT PRIMARY KEY, code_hash TEXT NOT NULL, expires_at INTEGER NOT NULL,
          password_hash TEXT NOT NULL, salt TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS projects (
          id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
          title TEXT NOT NULL, request TEXT NOT NULL, result_json TEXT NOT NULL,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP,
          FOREIGN KEY(user_id) REFERENCES users(id)
        );
        ''')


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 240000).hex()
    return digest, salt


def valid_email(email):
    return bool(re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", email))


def send_verification_code(email, code):
    """Send the signup verification code through the Resend HTTPS API."""
    if not RESEND_API_KEY:
        raise RuntimeError("Email service is not configured. Add RESEND_API_KEY in Render Environment Variables.")
    if not RESEND_FROM_EMAIL:
        raise RuntimeError("Email sender is not configured. Add RESEND_FROM_EMAIL in Render Environment Variables.")

    payload = {
        "from": RESEND_FROM_EMAIL,
        "to": [email],
        "subject": "Your BriefReady verification code",
        "text": (
            f"Your BriefReady verification code is {code}.\n\n"
            "It expires in 10 minutes. If you did not request this, ignore this email."
        ),
    }
    request = Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {RESEND_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "BriefReady/1.0",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=20) as response:
