import pytest
from fastapi.testclient import TestClient

from workbench.app import create_app


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        yield c
