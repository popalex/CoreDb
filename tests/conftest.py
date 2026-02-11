"""
Shared test configuration and cleanup.

This conftest.py ensures that all test-generated database files and backup
files are cleaned up after the test session completes.
"""

import glob
import os

import pytest


# Patterns for files that tests may create in the project root
_CLEANUP_PATTERNS = [
    "test_*.db",
    "test_*.db.backup.*",
    "corruption_*.db",
    "corruption_*.db.backup.*",
]


@pytest.fixture(autouse=True, scope="session")
def cleanup_test_artifacts():
    """Clean up all test-generated database and backup files after the session."""
    # Let all tests run first
    yield

    # Post-session cleanup
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for pattern in _CLEANUP_PATTERNS:
        for filepath in glob.glob(os.path.join(project_root, pattern)):
            try:
                os.remove(filepath)
            except OSError:
                pass
