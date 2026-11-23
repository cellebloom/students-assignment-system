
import ast, os, sys

root = sys.argv[1]
problems = []
for dirpath, dirnames, filenames in os.walk(root):
    dirnames[:] = [
        d for d in dirnames
        if d not in {".venv", "venv", "_wheels", "_extracted", "__pycache__", "media", "migrations", "staticfiles"}
        and not d.startswith("pip-")
    ]
    for name in filenames:
        if not name.endswith(".py"):
            continue
        path = os.path.join(dirpath, name)
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        try:
            tree = ast.parse(source, filename=path)
        except SyntaxError as exc:
            problems.append("%s: SYNTAX %s" % (path, exc))
            continue
        imported = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported[(alias.asname or alias.name.split(".")[0])] = node.lineno
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    imported[(alias.asname or alias.name)] = node.lineno
        used = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                used.add(node.id)
            elif isinstance(node, ast.Attribute):
                pass
        # names used as attribute bases
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                base = node
                while isinstance(base, ast.Attribute):
                    base = base.value
                if isinstance(base, ast.Name):
                    used.add(base.id)
        # string annotations
        text_used = source
        for alias, lineno in imported.items():
            if alias in used:
                continue
            # allow re-export markers and explicit noqa
            line = source.splitlines()[lineno - 1]
            if "noqa" in line or alias in ("annotations",):
                continue
            problems.append("%s:%d unused import %s" % (path, lineno, alias))
for p in problems:
    print(p)
print("PROBLEMS", len(problems))
