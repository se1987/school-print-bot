# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

学校プリント管理Bot — A LINE messaging bot for Japanese parents to manage school documents. Parents send screenshots/PDFs of school printouts via LINE, and the bot uses Gemini AI to extract tasks, events, and deadlines, registers them to Google Calendar, then sends personalized daily reminders filtered by each child's grade.

## Development Commands

```bash
# Install dependencies
pip install -r requirements.txt -r requirements-dev.txt

# Run tests (same as CI: .github/workflows/test.yml, Python 3.12)
pytest tests/ -v

# Run locally (with hot reload)
python src/main.py

# Production (Railway)
uvicorn main:app --host 0.0.0.0 --port $PORT --app-dir src

# One-off scripts
python scripts/authorize_google.py   # Google OAuth → prints JSON for GOOGLE_CALENDAR_CREDENTIALS_JSON
python scripts/setup_richmenu.py     # Create/upload LINE rich menu and set it as default
```

No lint command is configured. Docker (`Dockerfile`, `docker-compose.yml`) is also available.

Dependency updates come from Dependabot (`.github/dependabot.yml`): pip and GitHub Actions are checked every Monday 04:00 JST, with a 3-day cooldown after each release. Minor/patch updates arrive grouped in one PR; majors arrive as separate PRs. Nothing is auto-merged — PRs are reviewed (CI green + `pytest`) before merging.

PR reviews also come from CodeRabbit, configured in `.coderabbit.yaml` (Japanese comments, `chill` profile, path-specific instructions, Ruff and secret scanning enabled). `.claude/settings.json` has a PostToolUse(Bash) hook (`.claude/hooks/on-pr-created.sh`): when a Bash command creates a PR and its output contains the PR URL, it tells Claude to subscribe to the PR's activity (CI monitoring) and to create an hourly scheduled task that runs `.claude/hooks/review-nudge.sh OWNER REPO N`. The review bot is set in `.claude/hooks/review-bot.conf` (`REVIEWER=coderabbit` here; `codex` is also supported, and the scripts are shared as-is with other repositories that use Codex). The script posts `@coderabbitai review` (or `@codex review`) only when the head commit has not been reviewed by that bot (no review on that `commit_id` and the head SHA is not in its summary comment — clean reviews leave no review object) and the last such request is over ~1 hour old (a CodeRabbit rate-limit notice also carries the SHA, so it is not counted as a review). It asks at most 3 times per commit, then prints `GAVE_UP` so a bot that never answers (rate limit, missing setup) is not pinged forever; it prints `CLOSED` once the PR is closed/merged so the task can be deleted. When creating a PR with `gh api`, keep `html_url` in the output (not `--jq .number`), or the hook cannot detect it.

The repository is public: never commit credentials, LINE user IDs, real names, or incident-specific details; `docs/operations.md` holds runbooks only.

## Environment Variables

Copy `.env.example` and fill in:
- `LINE_CHANNEL_SECRET` — LINE webhook signature verification (required)
- `LINE_CHANNEL_ACCESS_TOKEN` — LINE API authentication (required)
- `GEMINI_API_KEY` — Google Gemini API key (required)
- `GOOGLE_CALENDAR_CREDENTIALS_JSON` — OAuth credentials JSON from `scripts/authorize_google.py` (optional; if unset, calendar integration is skipped and everything else works)
- `GOOGLE_CALENDAR_ID` — Target calendar (optional; default `primary`)
- `DB_PATH` — SQLite file path (optional; default `school_prints.db`, `/app/data/school_prints.db` recommended for Docker)
- `PORT` — Server port (default: 8000)

`main.py:validate_env` exits on startup if a required variable is missing.

## Architecture

```
LINE Webhook → FastAPI (main.py) ── returns 200 immediately, processes in background
                  ↓
          line_handler.py       ← routes messages/postbacks, formats responses
         /      |       |       \
gemini_client.py  database.py  google_calendar.py  line_client.py
(AI analysis)    (SQLite)      (Calendar REST API) (LINE API wrapper)
       ↓
verification.py — consistency checks on extracted tasks (pure functions)
dates.py        — JST / weekday / "11/5(木)" formatting helpers

scheduler.py — APScheduler jobs (daily reminders, April grade advance)
```

**Module responsibilities:**
- `main.py` — FastAPI app, env validation, webhook endpoint (`/callback`), lifespan (inits DB, starts scheduler). Webhook events run as background tasks so LINE gets a 200 before Gemini analysis finishes (avoids 499 timeouts on heavy PDFs).
- `line_handler.py` — Message routing (image/PDF/text), postback handling (Quick Reply buttons), child management commands, calendar mode settings, response formatting
- `line_client.py` — reply / push / Quick Reply / content download wrappers around LINE Messaging API (lazy-initialized async client)
- `gemini_client.py` — Gemini 2.5 Flash calls; extracts grade, tasks, events, notes as structured JSON. Each task also carries `source_text` (short quote of the print text the date was read from) and `weekday_on_print` (the weekday printed next to it, normalized to one of 月〜日 or `None`); `_normalize_task` makes these fields safe to display and canonicalizes `due_date` to `YYYY-MM-DD` when it is readable (unreadable strings are kept as-is, blank ones become `None`). "Today" in the prompt is computed in JST.
- `verification.py` — `check_tasks(tasks)` returns per-task ⚠️ warnings, no I/O: printed weekday vs. `due_date` weekday (suggests the matching date within ±3 days), the same print row read onto two consecutive days (identical `source_text`; without it, identical title + description + dismissal times), and a `due_date` more than 60 days past / 400 days ahead (year misread). Runs on the whole Gemini result in `_save_and_reply`, before duplicate filtering.
- `dates.py` — `JST`, `today_jst()`, `fiscal_year_start()` (April-based school year), `weekday_ja()`, `format_date_ja()` (`"11/5(木)"`, year shown only when it differs from the current year)
- `google_calendar.py` — Registers tasks via Google Calendar API v3 (`googleapiclient`), with duplicate-event check. `RefreshError` (e.g. `invalid_grant`) is caught both in `_get_credentials` and around the API calls in `register_task_to_calendar` — the stored credentials JSON has no `expiry`, so in practice the refresh happens on a 401 inside `.execute()` — so calendar failures don't abort PDF analysis. All-day events use an exclusive `end.date` (due_date + 1 day).
- `database.py` — SQLite CRUD; grade-matching logic for filtering tasks by child's grade; per-user calendar mode. `find_duplicate_task` compares `due_date` after `dates.normalize_iso_date` on both sides, so rows saved before extraction was canonicalized (`2027-5-1`) still match a re-sent print (unreadable values are compared as-is)
- `scheduler.py` — APScheduler cron jobs pinned to JST (independent of host time zone): 7:00 AM JST daily reminders per child; April 1 9:00 AM JST automatic grade advance; 3:00 AM JST daily purge of data older than the previous school year (see Data retention)

## Database Schema

Four SQLite tables (created in `database.py:init_db`; new columns are added via `ALTER TABLE` migrations there, and `_normalize_stored_due_dates` rewrites readable `due_date` values saved before canonicalization to `YYYY-MM-DD` — reminders and task lists compare `due_date` as strings in SQL):
- **prints** — Raw document records (user_id, grade, original_text, summary)
- **tasks** — Extracted items (print_id, title, description, due_date, task_type, target_grades JSON, dismissal_times JSON, is_registered_to_calendar, calendar_event_id, is_reminded)
- **children** — Registered child profiles (user_id, name, grade)
- **user_settings** — Per-user settings (user_id, calendar_mode: `auto` / `off` / `ask`, default `auto`)

`target_grades` and `dismissal_times` are stored as JSON strings to support multi-grade documents.

**Data retention.** `database.purge_old_records(cutoff)` physically deletes tasks with `due_date` before the start of the previous school year (`due_date` is read leniently with `dates.normalize_iso_date` — `" 2027-05-01"` or `2027-5-1` would sort as old if compared as strings; tasks with no `due_date` or an unreadable one are judged by `created_at` in JST, so they too go once the retention period passes) and prints created before it that no longer have any tasks. The current and previous school years are kept so `find_duplicate_task` still catches a re-sent print from last year (otherwise it would be re-registered to the calendar) and `全タスク` can look back. Google Calendar events are never touched. The job runs daily so a missed April 1 run catches up; with a fixed cutoff it is idempotent.

## Key Domain Logic

**Grade-specific dismissal times** is the core differentiator. A single school print may list different dismissal times per grade (e.g., 1〜4年 at 13:00, 5年 at 13:30). The bot must:
1. Parse range notation (`1〜4年`, `1-4年`, `1～4年`) in `database.py:is_task_relevant_to_child`
2. Show only the relevant dismissal time for each registered child via `get_dismissal_time_for_child`

**Calendar modes** (`user_settings.calendar_mode`):
- `auto` — register tasks to Google Calendar right after analysis
- `off` — never register
- `ask` — show Quick Reply buttons (`cal_register` / `cal_skip` postbacks) after each analysis

Re-uploading a print whose tasks already exist re-registers tasks that were not yet on the calendar (e.g., after the mode was changed).

**Extraction evidence in the reply.** Table-style prints (学年だより) can make Gemini read a date one row off, so the analysis reply shows, per task, the date with its weekday, `📝 原文:「…」` (the `source_text` quote) and any ⚠️ from `verification.check_tasks`; the footer counts the warnings and points the parent to fix the event in Google Calendar. Warnings do not block registration — in `auto` mode the event is already on the calendar by the time the reply is sent.

**LINE user commands:**
| Input | Action |
|-------|--------|
| Image/PDF | Analyze with Gemini, store tasks, register to calendar per mode |
| Keyword text | Full-text search of past prints |
| `タスク一覧` | List pending tasks (each with its `#id`) |
| `全タスク` | List all tasks including overdue (each with its `#id`) |
| `予定削除 ID [ID ...]` (also `タスク削除`) | Delete own tasks by the `#id` shown in the lists: shows the targets with Quick Reply `task_delete` / `task_delete_cancel` postbacks, then deletes the rows and, for registered ones, the Google Calendar event (`delete_calendar_event`; 404/410 count as already gone). Up to 30 per command (postback data ≤ 300 chars) |
| `通知テスト` | Run the reminder immediately |
| `子ども登録 NAME GRADE` | Register child (e.g., `子ども登録 たろう 1年`) |
| `子ども一覧` | List children |
| `子ども削除 NAME` | Remove child |
| `カレンダー設定` | Show/switch calendar mode via buttons |
| `ヘルプ` | Show help |

## Google OAuth Notes

- The calendar integration calls the Google Calendar REST API directly from deterministic Python code (scope: `calendar.events`). Gemini only extracts data; it does not call Google APIs. The app does not use Google Workspace MCP. Not using MCP alone does not settle whether Google classifies the OAuth client as agentic, though — in `auto` mode Gemini's output decides which events are created on the user's behalf. When Google changes its agentic-client rules (e.g. the `is_agentic` setting), assess the client against Google's current criteria in the Cloud Console docs rather than relying on this note.
- The OAuth consent screen must be in production ("公開") — in testing mode refresh tokens expire after 7 days.
- Re-auth: run `scripts/authorize_google.py` and replace `GOOGLE_CALENDAR_CREDENTIALS_JSON` in Railway.

## Deployment (Railway)

1. Push to GitHub
2. Set env vars in Railway dashboard
3. Set LINE webhook URL to `https://your-app.up.railway.app/callback`
4. Mount a Railway Volume on the directory of `DB_PATH` — the container filesystem is ephemeral, so SQLite data is lost on redeploy otherwise

See `docs/operations.md` for console-side settings that are easy to lose (Volume, OAuth publishing, Gemini billing) and the secret-rotation runbook for a suspected leak.
