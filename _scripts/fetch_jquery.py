
import os, sys, urllib.request, ssl

static_vendor = os.path.join(sys.argv[1], "static", "vendor")
urls = [
    "https://cdn.jsdelivr.net/npm/jquery@3.7.1/dist/jquery.min.js",
    "https://cdnjs.cloudflare.com/ajax/libs/jquery/3.7.1/jquery.min.js",
]
ctx = ssl.create_default_context()
dest = os.path.join(static_vendor, "jquery.min.js")
for url in urls:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=45, context=ctx) as resp:
            data = resp.read()
        with open(dest, "wb") as fh:
            fh.write(data)
        print("OK", url, len(data))
        break
    except Exception as exc:
        print("FAIL", url, exc)
