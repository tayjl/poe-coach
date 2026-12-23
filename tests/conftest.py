import pytest


@pytest.fixture(autouse=True)
def _no_real_user_folders(tmp_path_factory, monkeypatch):
    """Keep Services built without explicit paths off the machine's real Documents/APPDATA."""
    docs = tmp_path_factory.mktemp("documents")
    monkeypatch.setattr("poecoach.platform.paths.documents_dir", lambda: docs)
    downloads = tmp_path_factory.mktemp("downloads")
    monkeypatch.setattr("poecoach.platform.paths.downloads_dir", lambda: downloads)
    monkeypatch.delenv("APPDATA", raising=False)
    # no Steam or standalone install: the owner's real Client.txt is never found
    monkeypatch.setattr("poecoach.platform.paths._program_files_dirs", lambda: [])
    monkeypatch.setattr("poecoach.platform.paths._steam_dirs", lambda: [])
