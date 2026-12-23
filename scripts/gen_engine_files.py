"""Generate src/poecoach/engine/engine_files.json: where each engine file sits in the release zip.

Usage: uv run python scripts/gen_engine_files.py [--check ENGINE_DIR] [--out FILE]

Run it after changing [engine] or [extract] in engine/pin.toml. It reads the zip's own directory and
the wanted files with HTTP Range requests (about 6 MB, not the whole zip) and hashes each file.
A partial download can't prove the zip's SHA-256, so also pass --check with a folder unpacked from
the verified zip (it is only read): every file must be byte for byte the same there.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import struct
import sys
import zipfile
import zlib
from pathlib import Path

from poecoach.engine.manager import (
    _HERE,
    EngineFile,
    EngineFiles,
    _safe_name,
    _urlopen,
    fetch_range,
    load_pin,
    sha256_file,
)


class RemoteFile(io.RawIOBase):
    """Just enough of a file for zipfile to find and read the zip's directory."""

    def __init__(self, url: str, size: int) -> None:
        self.url, self.size, self.pos = url, size, 0

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = 0) -> int:
        self.pos = offset + (0, self.pos, self.size)[whence]
        return self.pos

    def read(self, n: int = -1) -> bytes:
        n = self.size - self.pos if n < 0 else min(n, self.size - self.pos)
        if n <= 0:
            return b""
        data = fetch_range(_urlopen, self.url, self.pos, n)
        self.pos += len(data)
        return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", type=Path, help="unpacked engine folder to compare with")
    ap.add_argument("--out", type=Path, default=_HERE / "engine_files.json")
    args = ap.parse_args(argv)
    pin = load_pin(files=False)

    with zipfile.ZipFile(RemoteFile(pin.url, pin.size)) as zf:
        infos = {i.filename: i for i in zf.infolist() if not i.is_dir() and pin.wants(i.filename)}
    listed = EngineFiles(
        pin.tag,
        pin.sha256,
        pin.size,
        tuple(
            EngineFile(
                _safe_name(n), i.header_offset, i.compress_size, i.compress_type, i.file_size, ""
            )
            for n, i in infos.items()
        ),
    )
    rows = []
    for start, end, files in listed.ranges:
        buf = fetch_range(_urlopen, pin.url, start, end - start)
        for f in files:
            entry = buf[f.local_header_offset - start : f.end - start]
            name_len, extra_len = struct.unpack("<HH", entry[26:30])
            if entry[30 : 30 + name_len] != f.path.encode() or extra_len:
                raise SystemExit(f"{f.path}: unexpected local header (the app expects no extra)")
            body = entry[30 + name_len :]
            data = zlib.decompress(body, -15) if f.compression == 8 else body
            if len(data) != f.extracted_size or zlib.crc32(data) != infos[f.path].CRC:
                raise SystemExit(f"{f.path}: does not match the zip's own checksum")
            sha = hashlib.sha256(data).hexdigest()
            if args.check and sha256_file(args.check / f.path) != sha:
                raise SystemExit(f"{f.path}: differs from {args.check}")
            rows.append(
                [f.path, f.local_header_offset, f.compressed_size]
                + [f.compression, f.extracted_size, sha]
            )
    head = {"tag": pin.tag, "zip_sha256": pin.sha256, "zip_size": pin.size}
    lines = ",\n".join(json.dumps(r, separators=(",", ":")) for r in sorted(rows))
    args.out.write_bytes((json.dumps(head)[:-1] + ', "files": [\n' + lines + "\n]}\n").encode())
    print(
        f"wrote {args.out}: {len(rows)} files, {len(listed.ranges)} requests, "
        f"{listed.download_bytes} bytes to download, {listed.extracted_bytes} on disk"
        + (f"; all equal to {args.check}" if args.check else "; NOT compared with a verified copy")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
