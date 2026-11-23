"""Run local checkpoint checks, preserving output and nonzero exit statuses."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'qa' / 'week9_retest'
OUT.mkdir(parents=True, exist_ok=True)
commands = {
    'check': ['manage.py', 'check'],
    'migrations': ['manage.py', 'makemigrations', '--check', '--dry-run'],
    'tests': ['-m', 'coverage', 'run', '--source=apps,config', 'manage.py', 'test', 'apps.plagiarism'],
    'coverage': ['-m', 'coverage', 'report', '--omit=*/test*.py,*/migrations/*'],
    'smoke': ['_scripts/smoke_check.py'],
    'pages': ['_scripts/page_check.py'],
    'lint': ['-m', 'ruff', 'check', 'apps', 'config'],
    'security': ['-m', 'bandit', '-r', 'apps', 'config'],
}
statuses = {}
for name, args in commands.items():
    with (OUT / (name + '.log')).open('w', encoding='utf-8') as output:
        result = subprocess.run([sys.executable, *args], cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
    statuses[name] = result.returncode
    print(name, result.returncode)
(OUT / 'exit_codes.json').write_text(json.dumps(statuses, indent=2), encoding='utf-8')
sys.exit(int(any(statuses.values())))
