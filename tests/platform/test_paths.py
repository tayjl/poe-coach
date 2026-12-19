from pathlib import Path

from poecoach.platform.paths import (
    buildplanner_dir,
    config_ini_path,
    documents_dir,
    find_client_log,
    poe2_docs_dir,
)


def _make_game(library: Path, installdir: str = "Path of Exile 2") -> Path:
    steamapps = library / "steamapps"
    (steamapps / "common" / installdir / "logs").mkdir(parents=True)
    (steamapps / "appmanifest_2694490.acf").write_text(
        f'"AppState"\n{{\n\t"appid"\t\t"2694490"\n\t"installdir"\t\t"{installdir}"\n}}\n'
    )
    log = steamapps / "common" / installdir / "logs" / "Client.txt"
    log.write_text("x")
    return log


def _vdf(steam: Path, *libraries: Path) -> None:
    (steam / "steamapps").mkdir(parents=True, exist_ok=True)
    body = "".join(
        f'\t"{i}"\n\t{{\n\t\t"path"\t\t"{str(p).replace(chr(92), chr(92) * 2)}"\n\t}}\n'
        for i, p in enumerate(libraries)
    )
    (steam / "steamapps" / "libraryfolders.vdf").write_text(f'"libraryfolders"\n{{\n{body}}}\n')


def test_client_log_in_second_steam_library(tmp_path):
    steam, other = tmp_path / "Steam", tmp_path / "SteamLibrary"
    _vdf(steam, steam, other)
    log = _make_game(other)
    assert find_client_log([steam], []) == log


def test_client_log_in_default_library_and_custom_installdir(tmp_path):
    steam = tmp_path / "Steam"
    _vdf(steam, steam)
    log = _make_game(steam, "PoE2 Custom")
    assert find_client_log([steam], []) == log


def test_library_without_manifest_is_skipped(tmp_path):
    steam, other = tmp_path / "Steam", tmp_path / "Lib"
    _vdf(steam, steam, other)
    (other / "steamapps" / "common" / "Path of Exile 2" / "logs").mkdir(parents=True)
    assert find_client_log([steam], []) is None


def test_standalone_fallback(tmp_path):
    d = tmp_path / "Grinding Gear Games" / "Path of Exile 2"
    (d / "logs").mkdir(parents=True)
    (d / "logs" / "Client.txt").write_text("x")
    assert find_client_log([tmp_path / "NoSteam"], [d]) == d / "logs" / "Client.txt"


def test_nothing_found_returns_none(tmp_path):
    assert find_client_log([tmp_path], [tmp_path]) is None


def test_docs_paths(tmp_path):
    docs = tmp_path / "Documents"
    poe = docs / "My Games" / "Path of Exile 2"
    (poe / "BuildPlanner").mkdir(parents=True)
    (poe / "poe2_production_Config.ini").write_text("x")
    assert poe2_docs_dir(docs) == poe
    assert config_ini_path(poe) == poe / "poe2_production_Config.ini"
    assert buildplanner_dir(poe) == poe / "BuildPlanner"


def test_docs_paths_missing_return_none(tmp_path):
    assert poe2_docs_dir(tmp_path) is None
    assert config_ini_path(tmp_path) is None
    assert buildplanner_dir(tmp_path) is None


def test_documents_dir_never_raises():
    result = documents_dir()
    assert result is None or result.is_dir()
