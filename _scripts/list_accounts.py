
import os, sys
sys.path.insert(0, ".")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
import django
django.setup()
from django.contrib.auth import get_user_model
from apps.accounts.services import get_role
User = get_user_model()
print("%-14s %-10s %-8s %-10s %s" % ("USERNAME", "ROLE", "ACTIVE", "IS_SUPER", "DISPLAY NAME"))
print("-" * 66)
for u in User.objects.order_by("id"):
    print("%-14s %-10s %-8s %-10s %s" % (u.username, get_role(u), u.is_active, u.is_superuser,
                                         (getattr(getattr(u, "profile", None), "display_name", "") or "")))
print("\ntotal accounts:", User.objects.count())
