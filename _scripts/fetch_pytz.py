
import re, sys, os, urllib.request

out = sys.argv[1]
html = urllib.request.urlopen("https://pypi.org/simple/pytz/", timeout=30).read().decode("utf-8", "replace")
links = [l.split("#")[0] for l in re.findall(r'href="([^"]+)"', html)]
links = [l for l in links if l.endswith(".whl") and "py2.py3-none-any" in l]
links.sort()
url = links[-1]
dest = os.path.join(out, url.split("/")[-1])
if not (os.path.exists(dest) and os.path.getsize(dest) > 0):
    with urllib.request.urlopen(url, timeout=120) as resp, open(dest, "wb") as fh:
        fh.write(resp.read())
print("OK", os.path.basename(dest), os.path.getsize(dest))
