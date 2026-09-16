"""Keep relative test artifacts in a separate directory for each test."""

import pytest


@pytest.fixture(autouse=True)
def isolated_working_directory(tmp_path):
    with pytest.MonkeyPatch.context() as working_directory:
        working_directory.chdir(tmp_path)
        yield
