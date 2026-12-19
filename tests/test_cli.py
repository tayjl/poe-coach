from importlib.metadata import version

import pytest

from poecoach import __version__
from poecoach.cli.main import main


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"poecoach {__version__}"


def test_no_args_prints_help_and_exits_zero(capsys):
    assert main([]) == 0
    assert "usage: poecoach" in capsys.readouterr().out


def test_version_matches_package_metadata():
    assert __version__ == version("poecoach")
