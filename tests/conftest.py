import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("FACECONN_HOME", tempfile.mkdtemp(prefix="faceconn_"))

from connector.store import Store  # noqa: E402
import mock_server.server as mock  # noqa: E402


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "c.db")
    yield s
    s.close()


@pytest.fixture
def server():
    srv, url = mock.start(0)
    yield url
    srv.shutdown()
