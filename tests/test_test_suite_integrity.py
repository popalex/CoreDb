import ast
import re
import tomllib
import warnings
from pathlib import Path


TEST_ROOT = Path(__file__).parent
REPOSITORY_ROOT = TEST_ROOT.parent
WORKFLOW_ROOT = REPOSITORY_ROOT / ".github" / "workflows"
ACTION_REFERENCE = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)")
IMMUTABLE_ACTION_REFERENCE = re.compile(
    r"^[^@\s]+@[0-9a-fA-F]{40}$"
)
JOB_BLOCK = re.compile(
    r"(?ms)^  (?P<name>[a-zA-Z0-9_-]+):\n"
    r"(?P<body>.*?)(?=^  [a-zA-Z0-9_-]+:\n|\Z)"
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


def test_supported_windows_runtime_runs_the_complete_suite() -> None:
    workflow_path = WORKFLOW_ROOT / "build-and-run-tests.yml"
    source = workflow_path.read_text(encoding="utf-8")
    jobs = {
        match.group("name"): match.group("body")
        for match in JOB_BLOCK.finditer(source)
    }

    assert "windows" in jobs
    windows_job = jobs["windows"]
    assert "runs-on: windows-latest" in windows_job
    assert "timeout-minutes: 20" in windows_job
    assert 'python-version: "3.12"' in windows_job
    assert "python -W error::SyntaxWarning -m pytest" in windows_job
    assert "--numprocesses=2" in windows_job
    assert "--junit-xml=test-results.xml" in windows_job
    assert "--durations=20" in windows_job
    requirements = (
        REPOSITORY_ROOT / "requirements.txt"
    ).read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("pytest-xdist==") for line in requirements)


def test_core_package_line_coverage_floor_is_a_ci_gate() -> None:
    project = tomllib.loads(
        (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    coverage = project["tool"]["coverage"]

    assert coverage["run"]["source"] == ["coredb"]
    assert coverage["report"] == {
        "fail_under": 89,
        "precision": 2,
        "show_missing": True,
    }

    requirements = (
        REPOSITORY_ROOT / "requirements.txt"
    ).read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("coverage==") for line in requirements)

    workflow_path = WORKFLOW_ROOT / "build-and-run-tests.yml"
    source = workflow_path.read_text(encoding="utf-8")
    jobs = {
        match.group("name"): match.group("body")
        for match in JOB_BLOCK.finditer(source)
    }

    assert "coverage" in jobs
    coverage_job = jobs["coverage"]
    assert "runs-on: ubuntu-latest" in coverage_job
    assert 'python-version: "3.12"' in coverage_job
    assert "python -m pip install -r requirements.txt" in coverage_job
    assert "python -m coverage run -m pytest" in coverage_job
    assert "python -m coverage report" in coverage_job
    assert "continue-on-error" not in coverage_job


def test_python_correctness_lint_is_a_ci_gate() -> None:
    project = tomllib.loads(
        (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    ruff = project["tool"]["ruff"]

    assert ruff["target-version"] == "py311"
    assert ruff["lint"]["select"] == ["E4", "E7", "E9", "F"]

    requirements = (
        REPOSITORY_ROOT / "requirements.txt"
    ).read_text(encoding="utf-8").splitlines()
    assert any(line.startswith("ruff==") for line in requirements)

    workflow_path = WORKFLOW_ROOT / "build-and-run-tests.yml"
    source = workflow_path.read_text(encoding="utf-8")
    jobs = {
        match.group("name"): match.group("body")
        for match in JOB_BLOCK.finditer(source)
    }

    assert "lint" in jobs
    lint_job = jobs["lint"]
    assert "runs-on: ubuntu-latest" in lint_job
    assert 'python-version: "3.12"' in lint_job
    assert "python -m pip install -r requirements.txt" in lint_job
    assert "python -m ruff check coredb tests" in lint_job
    assert "continue-on-error" not in lint_job
