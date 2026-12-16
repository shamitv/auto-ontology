# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Run a local Py-Ontology development instance."""

import argparse
import signal
import sys
from collections.abc import Sequence

from py_ontology import OntologyService, __version__


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="py-ontology", description=__doc__)
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    commands = parser.add_subparsers(dest="command")
    start = commands.add_parser(
        "start",
        help="start the local service in the foreground",
        description="Start the development status server. Press Ctrl+C to stop.",
        argument_default=argparse.SUPPRESS,
    )
    start.add_argument("--config", help="path to a TOML configuration file")
    start.add_argument("--data-dir", help="private instance directory")
    start.add_argument("--host", help="loopback address (default 127.0.0.1)")
    start.add_argument("--port", type=int, help="port (default 3010, 0 for automatic)")
    start.add_argument("--log-level", help="server log level (default INFO)")
    options = vars(parser.parse_args(argv))
    if options.pop("command") is None:
        parser.print_help()
        return 0

    # Unwind the context manager for both terminal interrupts and SIGTERM.
    previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        with OntologyService(**options) as service:
            print(
                f"Py-Ontology {__version__} (development) at {service.url}", flush=True
            )
            service.wait()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(f"{parser.prog}: {error}", file=sys.stderr)
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous)
    return 0
