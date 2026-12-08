# BriefReady — Fresh Gemini Edition

This is a clean new copy of BriefReady. It contains the application code only; it does NOT include any old SQLite database, users, accounts, saved projects, or previous analysis data. On first run, `app.py` creates a brand-new empty `briefready.db` in this folder.

## Setup (Windows)
1. Extract the ZIP.
2. Open PowerShell in `BriefReady_Website_Code`.
3. Install packages: `py -m pip install -r requirements.txt`
4. Copy `.env.example` to `.env`.
5. Open `.env` and set `GEMINI_API_KEY` to your own Gemini API key. Default model is `gemini-2.5-flash`.
6. Run `py app.py` or double-click `run.bat`.
7. Open `http://127.0.0.1:8000`.

## Fresh database
The ZIP intentionally excludes `briefready.db`. The app creates a completely empty database on first launch. New users and projects created after launch will be saved in that new file. To reset all local app data later, stop the app and delete `briefready.db`; it will be recreated empty next time.

## Email and Google sign-in
Email/password registration requires SMTP settings (`SMTP_USER` and `SMTP_PASSWORD`) in `.env`. Google sign-in is optional and requires OAuth credentials in `.env`. These are independent of the Gemini API key.

## Gemini integration
BriefReady uses the official `google-genai` Python SDK and Gemini `generate_content` with JSON response mode. The API key stays server-side in `.env`. Gemini API usage may incur charges or be subject to quota limits. Never commit or share `.env`.

The original login, registration, email verification, Google OAuth, SQLite schema, saved project routes, and result UI are retained. The rule-based processor is no longer used for `/review`; requirement analysis calls Gemini.
