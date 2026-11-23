
import io, re, sys

path = sys.argv[1]
text = io.open(path, encoding="utf-8").read()

fields = ["需求编号", "需求名称", "涉及角色", "前置条件", "基本流程", "异常流程"]
positions = [(m.group(0), m.start()) for m in re.finditer(r"^### (FR\d\d) ", text, re.M)]
positions.append(("END", len(text)))
ok = True
for i in range(len(positions) - 1):
    name, start = positions[i]
    end = positions[i + 1][1]
    block = text[start:end]
    present = [f for f in fields if f in block]
    missing = [f for f in fields if f not in block]
    status = "OK " if not missing else "MISS"
    if missing:
        ok = False
    print("%-6s %s %d/6 %s" % (name, status, len(present), ("missing: " + ",".join(missing)) if missing else ""))
print("\nALL FRS COMPLETE:", ok)
print("FR sections found:", len(positions) - 1)
