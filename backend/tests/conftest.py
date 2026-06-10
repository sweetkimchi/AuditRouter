import os
import sys
import tempfile
from pathlib import Path

# isolate the whole suite in a temp data dir BEFORE any auditrouter import
_tmp = tempfile.mkdtemp(prefix="auditrouter-test-")
os.environ["AUDITROUTER_DATA_DIR"] = str(Path(_tmp) / "data")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["AUDITROUTER_DEV_BYPASS_PAYMENT"] = "1"
os.environ.pop("ANTHROPIC_API_KEY", None)  # force MockProvider

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND / "sample_data"))

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def corpus_dir() -> Path:
    import generate

    generate.OUT = Path(_tmp) / "corpus"
    generate.main()
    return generate.OUT


@pytest.fixture(scope="session")
def db_session():
    from auditrouter.db import SessionLocal, init_db

    init_db()
    db = SessionLocal()
    yield db
    db.close()
