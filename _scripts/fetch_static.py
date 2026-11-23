
import os, sys, urllib.request

static_vendor = os.path.join(sys.argv[1], "static", "vendor")
os.makedirs(static_vendor, exist_ok=True)

targets = {
    "bootstrap.min.css": "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css",
    "bootstrap.bundle.min.js": "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js",
    "jquery.min.js": "https://code.jquery.com/jquery-3.7.1.min.js",
}
for name, url in targets.items():
    dest = os.path.join(static_vendor, name)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = resp.read()
        with open(dest, "wb") as fh:
            fh.write(data)
        print("OK", name, len(data))
    except Exception as exc:
        print("FAIL", name, exc)
