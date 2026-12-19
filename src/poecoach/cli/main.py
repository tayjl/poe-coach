import argparse
from collections.abc import Sequence

from poecoach import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="poecoach",
        description="Path of Exile 2 build coach (early development).",
    )
    parser.add_argument("--version", action="version", version=f"poecoach {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0
