"""Launch the TagRip GUI, or the CLI when a subcommand is given."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cli_commands = {"lookup", "rip", "tag"}
    wants_cli = (
        "--cli" in argv
        or any(arg in cli_commands for arg in argv)
        or argv[:1] in (["-h"], ["--help"], ["--version"])
    )
    if wants_cli:
        from .cli import main as cli_main

        return cli_main([arg for arg in argv if arg != "--cli"])
    from .gui.app import run_app

    fake = "--fake-disc" in argv
    return run_app(fake_disc=fake)


if __name__ == "__main__":
    raise SystemExit(main())
