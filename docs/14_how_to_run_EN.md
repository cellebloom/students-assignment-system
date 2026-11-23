# How to Run This Project

Student Assignment Submission & Plagiarism Check System — Django 4.2 + DRF, SQLite, server-rendered pages.

---

## 1. One-time setup

Open PowerShell **in the project folder**. You are already there when the prompt shows
`...\week9_checkpoint3>`, so do not `cd` into it again.

```powershell
# Activate the bundled virtual environment
.venv\Scripts\Activate.ps1

# Check the interpreter resolves to the project venv
python -c "import sys; print(sys.prefix)"

# Install dependencies (already satisfied on this machine)
pip install -r requirements.txt

# Create local config
Copy-Item .env.example .env
```

The prompt should now start with `(.venv)`.

> **The bundled `.venv` was copied from another machine and has been repaired.**
> Its `pyvenv.cfg` used to point at `C:\Users\Lee Hui Yen\...`, which made activation
> fail with `No Python at ...` and `Fatal error in launcher`. Both paths are now
> rewritten to the local Python 3.11.9, and the `.exe` launchers (`pip.exe`,
> `django-admin.exe`, `coverage.exe`) were regenerated. All 13 pinned dependency
> versions match `requirements.txt` exactly, so **nothing needs reinstalling**.
> A backup of the original file is kept at `.venv\pyvenv.cfg.bak`.

If PowerShell refuses to run `Activate.ps1` with `AuthorizationManager check failed`,
allow local scripts once for the current user:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

Or skip activation entirely and call the interpreter by path — this needs no policy
change and no `PYTHONPATH`:

```powershell
.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8080
```

Building a fresh environment also works if you have network access:

```powershell
python -m venv .venv2
.venv2\Scripts\Activate.ps1
pip install -r requirements.txt
```

## 2. Prepare the database

```powershell
python manage.py migrate          # create tables
python manage.py seed_week7       # create demo accounts + one course
```

`seed_week7` is safe to run repeatedly — it reports `created: nothing new` when the
data already exists. It refuses to run when `DEBUG` is off, so it can never touch a
production database.

Demo accounts (passwords are in the command source):

| Username | Password | Role | Display name |
|---|---|---|---|
| `teacher01` | `Teacher#2026` | teacher | 李老师 |
| `student01` | `Student#2026` | student | 张三 |
| `student02` | `Student#2026` | student | 李四 |

**There is no admin account in the seed.** If you need one for the admin API or
Django admin, create it yourself:

```powershell
python manage.py createsuperuser
```

Note: `createsuperuser` makes a Django superuser but does not assign the
`admin` role used by the application's own permission checks. For the app's admin
features you need a `UserProfile.role = 'admin'`.

## 3. Start the server

```powershell
python manage.py runserver 127.0.0.1:8080
```

Then open **http://127.0.0.1:8080/login/** in your browser and log in as
`teacher01 / Teacher#2026`.

`--noreload` is useful during demos so the server does not restart mid-sentence, but
then any code or template change needs a manual restart.

## 4. Pages and API

Pages (server-rendered):

| URL | What it is |
|---|---|
| `/login/` | Login page |
| `/home/` | Dashboard |
| `/courses/` | My courses (teachers see "New course") |
| `/courses/<id>/` | Course detail: assignments + members tabs |
| `/assignments/<id>/` | Assignment detail: submissions, stats, plagiarism |
| `/admin/` | Django admin (superuser only) |

API base path: `/api/v1/` — session-authenticated, CSRF-protected, JSON envelope
`{success, data, error, request_id}`.

## 5. What to show in a demo

A short, reliable path that exercises every main feature:

1. **Log in** as `teacher01` → lands on `/courses/`.
2. **Create a course** — click "新建课程" (New course), fill in code, name, and pick a
   semester from the dropdown (e.g. `2026秋`). You become the course teacher.
3. **Add members** — open the course, "成员" (Members) tab, enter a user ID and role.
   *(See the caveat in section 7 — you have to type a numeric ID.)*
4. **Publish an assignment** — "新建作业" (New assignment), then publish it.
   Publishing requires a confirmation flag; the UI handles it.
5. **Submit as a student** — log out, log in as `student01`, upload a `.txt` file.
   Upload twice to show version history (v1 → v2).
6. **Run the plagiarism check** — back as `teacher01`, on the assignment page create a
   check task and run it. Needs **at least 2 students** to have submitted.
7. **View the report** — similarity scores with flagged pairs above the threshold.

## 6. Verify it works

```powershell
# Static checks
python manage.py check
python manage.py makemigrations --check --dry-run

# Test suites
python manage.py test                    # 112 tests
python _scripts\smoke_check.py           # 54 API checks
python _scripts\page_check.py            # 27 page checks
```

Live HTTP tests need the server running first:

```powershell
$env:E2E_BASE = "http://127.0.0.1:8080"
python _scripts\e2e_live.py              # 44 checks, main flow
python _scripts\e2e_boundary.py          # 5 checks, permissions
python _scripts\feature_matrix.py        # 88 checks, all 12 feature areas
```

`feature_matrix.py` really creates courses, publishes assignments, uploads files and
runs a plagiarism check. It prints the course code and IDs it created at the end so
you can clean them up.

## 7. Known limitations — say these honestly

These are real and worth stating up front rather than being caught by a question:

- **No admin account in the seed data.** Admin-only endpoints return 403 for teachers
  and students by design.
- **Adding a course member requires typing a numeric user ID.** Teachers cannot list
  accounts (`/api/v1/users/` is admin-only), so there is no picker in the UI. The API
  works correctly; the workflow is just not usable without knowing IDs.
- **Plagiarism needs 2–100 submissions.** A single submission fails with
  "成功解析的学生提交不足2份" — that is intended validation, not a bug.
- **Dependency audit fails.** `pip-audit` reports known CVEs in Django 4.2.16,
  pypdf 5.1.0, DRF 3.14.0 and sqlparse 0.5.0. **Do not present this as
  production-ready or publicly deployable.**
- **Not verified on the target platform.** Testing was done on Windows 10 +
  Python 3.11.9. The Linux/Python 3.12 record is historical.
- **No browser-automation tests.** Modal interactions, front-end validation and
  mobile layout were not tested by an automated browser.
- **Course codes are case-sensitive for uniqueness.** `CS-2026-01` and `cs-2026-01`
  can both exist. Logged as an open defect, not fixed.

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `No Python at '"C:\Users\...\python.exe'` | `pyvenv.cfg` still points at the old machine | Already repaired; if it recurs, restore `.venv\pyvenv.cfg.bak` or edit the two paths |
| `Fatal error in launcher: Unable to create process` | `.exe` launcher embeds a stale interpreter path | Regenerate with `python -m pip install --force-reinstall --no-deps pip`, or call `python -m pip` / `python -m django` instead |
| `AuthorizationManager check failed` | PowerShell execution policy blocks `Activate.ps1` | `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`, or use `.venv\Scripts\python.exe manage.py ...` |
| `Cannot find path '...\week9_checkpoint3\week9_checkpoint3'` | Already inside the project folder | Skip the `cd`; check with `Get-Location` |
| `ModuleNotFoundError: No module named 'jieba'` | Running system `python` instead of the venv | Activate the venv, or call `.venv\Scripts\python.exe` |
| `ModuleNotFoundError: No module named 'config'` | Script run from the wrong folder | `cd` to the project root first |
| `pip install` hangs with no output | No network access | Dependencies are already installed; skip this step |
| Port 8080 already in use | Old server still running | Use `8081`, or kill the old process |
| `403` when creating a course | Logged in as student/admin | Only teachers can create courses (by design) |
| Chinese text shows as `?` in PowerShell | Console encoding | Set `$env:PYTHONIOENCODING='utf-8'` |
| CSRF `403` on a manual API call | Token rotates after login | Re-read `csrf-token` from a page *after* logging in |
