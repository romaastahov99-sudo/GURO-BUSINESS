"""Находит имена, которые используются, но нигде в модуле не определены и не импортированы (ловит забытые import)."""
import ast
import builtins
import pathlib
import sys

here = pathlib.Path(__file__).resolve().parent
root = here.parent if (here.parent / "guro").is_dir() else here   # обычная или плоская сборка
bad = 0
for path in list((root / "guro").rglob("*.py")) + list(root.glob("guro_*.py")):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    defined = set(dir(builtins)) | {"__file__", "__name__"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                defined.add((a.asname or a.name).split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
            if not isinstance(node, ast.ClassDef):
                args = node.args
                for a in args.args + args.kwonlyargs + args.posonlyargs + ([args.vararg] if args.vararg else []) + ([args.kwarg] if args.kwarg else []):
                    defined.add(a.arg)
        elif isinstance(node, ast.Lambda):
            for a in node.args.args + node.args.kwonlyargs:
                defined.add(a.arg)
            if node.args.vararg:
                defined.add(node.args.vararg.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            defined.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            defined.add(node.name)
        elif isinstance(node, ast.comprehension):
            for n in ast.walk(node.target):
                if isinstance(n, ast.Name):
                    defined.add(n.id)
        elif isinstance(node, ast.Global):
            defined.update(node.names)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in defined:
            print(f"{path.relative_to(root)}:{node.lineno}: имя «{node.id}» не определено")
            bad += 1
print("OK: неопределённых имён нет" if not bad else f"Найдено проблем: {bad}")
sys.exit(1 if bad else 0)
