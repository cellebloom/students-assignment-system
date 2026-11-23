
import re, sys, os, urllib.request

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
targets = {
    "django": "Django-4.2.16-py3-none-any.whl",
    "djangorestframework": "djangorestframework-3.14.0-py3-none-any.whl",
    "asgiref": "asgiref-3.8.1-py3-none-any.whl",
    "sqlparse": "sqlparse-0.5.0-py3-none-any.whl",
}
for pkg, filename in targets.items():
    index = "https://pypi.org/simple/%s/" % pkg
    html = urllib.request.urlopen(index, timeout=30).read().decode("utf-8", "replace")
    links = re.findall(r'href="([^"]+)"', html)
    match = [l for l in links if l.split("#")[0].split("/")[-1] == filename]
    if not match:
        print("MISSING", pkg, filename)
        continue
    url = match[0].split("#")[0]
    dest = os.path.join(out, filename)
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        print("CACHED", filename)
        continue
    with urllib.request.urlopen(url, timeout=120) as resp, open(dest, "wb") as fh:
        fh.write(resp.read())
    print("OK", filename, os.path.getsize(dest))
print("DONE")
