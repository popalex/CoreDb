import ast
import re
import warnings
from pathlib import Path


TEST_ROOT = Path(__file__).parent
REPOSITORY_ROOT = TEST_ROOT.parent
WORKFLOW_ROOT = REPOSITORY_ROOT / ".github" / "workflows"
ACTION_REFERENCE = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)")
IMMUTABLE_ACTION_REFERENCE = re.compile(
    r"^[^@\s]+@[0-9a-fA-F]{40}$"
)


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


def test_workflow_actions_use_immutable_commits() -> None:
    mutable_references = []
    workflow_paths = sorted(WORKFLOW_ROOT.glob("*.yml")) + sorted(
        WORKFLOW_ROOT.glob("*.yaml")
    )

    for path in workflow_paths:
        for line_number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(),
            start=1,
        ):
            match = ACTION_REFERENCE.match(line)
            if match is None:
                continue

            reference = match.group(1)
            if reference.startswith("./"):
                continue
            if (
                reference.startswith("docker://")
                and "@sha256:" in reference
            ):
                continue
            if not IMMUTABLE_ACTION_REFERENCE.fullmatch(reference):
                mutable_references.append(
                    (str(path.relative_to(REPOSITORY_ROOT)), line_number, reference)
                )

    assert mutable_references == []
