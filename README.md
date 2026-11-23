# 学生作业提交与查重管理系统 — 第9周评审候选版本

最新交付状态见 `docs/10_checkpoint3.md`；运行及演示见 `docs/13_git_and_demo.md`。依赖扫描发现已知漏洞，本版仅用于本地可信样本演示，禁止标记为公网部署就绪。下文及第7/8周文档为历史记录。

最新运行方法、实现范围和限制见 `docs/08_week8_delivery.md`，测试说明见 `docs/09_test_report.md`。以下是保留的第7周历史说明，不代表当前查重模块状态。

Week 7 of the CP2 baseline: T13 (Django framework and development environment),
plus the Week 7 slice of T14 (accounts, roles, courses, members) and T15
(assignment publishing, submission versions).

## 1. Environment

* Python 3.11
* Django 4.2.16, Django REST Framework 3.14.0 (see requirements.txt)
* Development database: SQLite. PostgreSQL migration is T22 (Week 13).

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env      # then edit the values
python manage.py migrate
python manage.py createsuperuser # optional, for the admin account
python manage.py runserver
```

Pages: `/login/`, `/courses/`, `/courses/<id>/`, `/assignments/<id>/`.
API base path: `/api/v1/`.

## 2. Layout (CP2 config baseline §3)

```
config/          settings, urls, wsgi and the shared API conventions
apps/accounts/   authentication, role resolution, admin account management
apps/courses/    course and course membership
apps/assignments/assignment draft, publish and recipient snapshot
apps/submissions/upload validation, versions, download and statistics
apps/audit/      operation log
templates/       Django templates
static/          Bootstrap/jQuery extensions
tests/           cross-module tests (T17, Week 8)
docs/            implementation notes for the current iteration
```

`apps/plagiarism/` and `apps/grading/` are **not** created in Week 7: they belong
to T16 (Week 8) and T19/T20 (Week 10-11).

## 3. Scope guard

Implemented: FR01, FR02, FR03, FR04, FR05, FR06, FR07 (the Week 7 slice).
Not implemented, by design: FR08-FR11, the plagiarism engine, unit/functional
test suites, PostgreSQL verification, grading and student feedback.

## 4. Checks

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python _scripts\smoke_check.py
```
