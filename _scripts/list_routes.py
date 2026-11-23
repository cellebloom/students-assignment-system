
import os, sys
sys.path.insert(0, ".")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
import django
django.setup()
from django.urls import get_resolver

def walk(patterns, prefix=""):
    out = []
    for p in patterns:
        route = prefix + str(p.pattern)
        if hasattr(p, "url_patterns"):
            out.extend(walk(p.url_patterns, route))
        else:
            out.append(route)
    return out

routes = sorted(set(walk(get_resolver().url_patterns)))
api = [r for r in routes if r.startswith("api/")]
page = [r for r in routes if not r.startswith("api/") and not r.startswith("admin/")]
print("=== API v1 endpoints registered (%d) ===" % len(api))
for r in api:
    print("  " + r)
print("\n=== page routes ===")
for r in page:
    print("  " + r)
