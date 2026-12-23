import socket

import pytest
from pricehelpers import Setup


@pytest.fixture(autouse=True)
def _no_sockets(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a pricing test tried to use the network")

    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def setup(tmp_path):
    made = Setup(tmp_path)
    yield made
    made.close()
