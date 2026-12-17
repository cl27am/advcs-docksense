import os
import sys
import tempfile
from pathlib import Path

# Point the app at a throwaway data folder before anything imports app.config.
_tmp = Path(tempfile.mkdtemp(prefix="docksense-test-"))
os.environ["DOCKSENSE_DATA_DIR"] = str(_tmp)
os.environ["DOCKSENSE_DB"] = str(_tmp / "test.db")
os.environ["DOCKSENSE_COLLECT"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    from app import db
    return db.connect(tmp_path / "t.db")


@pytest.fixture(scope="session")
def demo_db():
    """Shared synthetic database (made-up data) with a trained model, used by the API tests."""
    from app import db
    from app.jobs import seed_demo, train
    c = db.connect()
    seed_demo.seed(c, days=10)
    report = train.run(c)
    return c, report
