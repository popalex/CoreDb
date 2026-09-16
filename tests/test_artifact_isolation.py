"""Check that test artifacts cannot overwrite each other or checkout files."""

from pathlib import Path


pytest_plugins = ["pytester"]


def test_relative_artifacts_are_isolated_and_checkout_files_survive(pytester):
    suite = pytester.path / "tests"
    suite.mkdir()
    conftest = Path(__file__).with_name("conftest.py")
    (suite / "conftest.py").write_text(
        conftest.read_text(encoding="utf-8"), encoding="utf-8"
    )
    sentinel = pytester.path / "test_existing.db"
    sentinel.write_bytes(b"pre-existing checkout data")
    (suite / "test_artifacts.py").write_text(
        '''from pathlib import Path
import pytest

@pytest.mark.parametrize("run", [1, 2])
def test_relative_files(run):
    for name in (
        "test_shared.db",
        "test_shared.db.lock",
        "test_shared.db.backup.1",
        "test_shared.db.corrupted.1",
    ):
        path = Path(name)
        assert not path.exists(), f"Another test left {name} behind"
        path.write_text(str(run))

class TestWorkingDirectoryCleanup:
    def setup_method(self):
        self.directory = Path.cwd() / "nested"
        self.directory.mkdir()

    def test_change_directory(self, monkeypatch):
        monkeypatch.chdir(self.directory)

    def teardown_method(self):
        assert Path.cwd() != self.directory
        self.directory.rmdir()
''',
        encoding="utf-8",
    )

    result = pytester.runpytest_subprocess("-q", str(suite))

    result.assert_outcomes(passed=3)
    assert sentinel.read_bytes() == b"pre-existing checkout data"
    assert list(pytester.path.glob("test_shared.db*")) == []
