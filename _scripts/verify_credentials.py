
import os, sys
sys.path.insert(0, ".")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
import django
django.setup()
from django.contrib.auth import authenticate

CANDIDATES = [
    ("teacher01", "Teacher#2026"),
    ("student01", "Student#2026"),
    ("student02", "Student#2026"),
]
for username, password in CANDIDATES:
    user = authenticate(username=username, password=password)
    print(("OK   " if user else "FAIL ") + username + " / " + password)
