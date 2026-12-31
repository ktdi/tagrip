"""Read a disc TOC in a child process.

python3-libdiscid is a Cython extension that calls discid_read_sparse without
releasing the GIL. A worker thread that calls libdiscid.read() therefore freezes
the GTK main loop while the drive spins up. Running the read in a subprocess
keeps that wait out of the GUI process.
"""

from __future__ import annotations

import json
import sys


def read_toc_payload(device: str) -> dict:
    import libdiscid

    disc = libdiscid.read(device)
    return {
        "ok": True,
        "first_track": int(disc.first_track),
        "last_track": int(disc.last_track),
        "leadout": int(disc.sectors),
        "offsets": [int(value) for value in disc.track_offsets],
        "lengths": [int(value) for value in disc.track_lengths],
        "disc_id": str(disc.id),
        "freedb_id": str(disc.freedb_id),
        "toc_string": str(disc.toc),
    }


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        json.dump({"ok": False, "error": "No CD device given."}, sys.stdout)
        return 2
    try:
        json.dump(read_toc_payload(args[0]), sys.stdout)
        return 0
    except Exception as exc:
        json.dump({"ok": False, "error": str(exc)}, sys.stdout)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
