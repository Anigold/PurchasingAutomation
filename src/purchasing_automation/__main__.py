"""Console-script and python -m entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .application import create_cli, create_services
from .cli.registry import CommandRegistrationError
from .cli.terminal import write_result
from .config import ConfigurationError, load_config
from .database import DatabaseError
from .logging import LogManager


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="purchasing", description="Purchasing Automation command-line toolkit.",
        epilog="Run without a command for the interactive CLI. Use 'purchasing help' to list commands.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", "-c", type=Path, help="Path to a TOML configuration file.")
    parser.add_argument("--plain", action="store_true", help="Use a normal prompt instead of panels.")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Command and its arguments.")
    options = parser.parse_args(argv)
    try:
        config = load_config(options.config)
        with LogManager(config.logging) as log_manager:
            services = create_services(config)
            services["database"].initialize()
            services["logging"] = log_manager
            with create_cli(config.cli, services=services,
                            logger=log_manager.get_logger("cli")) as cli:
                if options.command:
                    with log_manager.subscribe(lambda message: print(message, file=sys.stderr, flush=True)):
                        result = cli.execute(options.command[0], options.command[1:])
                    write_result(result)
                    return result.exit_code
                return cli.start(plain=options.plain, console_messages=log_manager)
    except (ConfigurationError, CommandRegistrationError, DatabaseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
