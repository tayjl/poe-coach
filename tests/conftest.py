import pytest


@pytest.fixture(autouse=True)
def _no_real_user_folders(tmp_path_factory, monkeypatch):
    """Keep Services built without explicit paths off the machine's real Documents/APPDATA."""
    docs = tmp_path_factory.mktemp("documents")
    monkeypatch.setattr("poecoach.platform.paths.documents_dir", lambda: docs)
    monkeypatch.delenv("APPDATA", raising=False)
