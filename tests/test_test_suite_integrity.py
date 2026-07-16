import ast
import warnings
from pathlib import Path


TEST_ROOT = Path(__file__).parent


def _test_scopes(tree: ast.Module):
    yield tree
    yield from (
        node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
    )


def test_test_modules_have_no_duplicate_test_names() -> None:
    duplicates = []
    for path in sorted(TEST_ROOT.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for scope in _test_scopes(tree):
            definitions = {}
            for node in scope.body:
                if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and node.name.startswith("test")):
                    definitions.setdefault(node.name, []).append(node.lineno)
            duplicates.extend(
                (path.name, name, lines)
                for name, lines in definitions.items()
                if len(lines) > 1
            )

    assert duplicates == []


def test_test_modules_compile_without_syntax_warnings() -> None:
    for path in sorted(TEST_ROOT.glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            compile(source, str(path), "exec")
