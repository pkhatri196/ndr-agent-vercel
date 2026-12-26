import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

# Isolated DB + no network LLM for every test run
os.environ["DATABASE_URL"] = "sqlite:///" + str(ROOT / ".pytest_ndr.db")
os.environ["GROQ_API_KEY"] = ""
os.environ["EVAL_HOOKS_ENABLED"] = "1"
os.environ["REMINDER_MINUTES"] = "30"

TEST_KEY = "tms_testkey123456"


@pytest.fixture(autouse=True)
def fresh_db():
    from app.db import Base, engine, init_db

    init_db()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def no_sleep():
    return lambda s: None
