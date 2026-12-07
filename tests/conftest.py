import json
import pathlib

import pytest

from jobagent import rules, tracker

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def default_targets():
    """rules.configure() changes module-level state; start every test from the defaults."""
    rules.configure()
    yield
    rules.configure()


@pytest.fixture
def raw_jobs():
    return json.loads((FIXTURES / "jobs.json").read_text(encoding="utf-8"))


@pytest.fixture
def profile():
    return (FIXTURES / "resume.md").read_text(encoding="utf-8")


@pytest.fixture
def store(tmp_path):
    return tracker.Store(str(tmp_path))
