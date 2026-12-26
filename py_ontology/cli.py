# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Run a local Py-Ontology development instance."""

import argparse
from getpass import getpass
import signal
import sys
from collections.abc import Sequence

from py_ontology import OntologyService, __version__
from py_ontology.service import BootstrapRequired


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="py-ontology", description=__doc__)
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    commands = parser.add_subparsers(dest="command")
    start = commands.add_parser(
        "start",
        help="start the local service in the foreground",
        description="Start the local API. On first launch, supply administrator settings or enter them at the terminal. Press Ctrl+C to stop.",
        argument_default=argparse.SUPPRESS,
    )
    start.add_argument("--config", help="path to a TOML configuration file")
    start.add_argument("--data-dir", help="private instance directory")
    start.add_argument("--host", help="loopback address (default 127.0.0.1)")
    start.add_argument("--port", type=int, help="port (default 3010, 0 for automatic)")
    start.add_argument("--log-level", help="server log level (default INFO)")
    reindex = commands.add_parser(
        "reindex",
        help="rebuild or resume local vector indexes for a stopped instance",
        description="Run as the instance owner with the service stopped. Compatible unfinished builds resume automatically.",
    )
    reindex.add_argument("--config", help="path to a TOML configuration file")
    reindex.add_argument("--data-dir", help="existing private instance directory")
    reindex.add_argument("--database", help="limit work to one catalog database")
    mode = reindex.add_mutually_exclusive_group()
    mode.add_argument(
        "--status",
        action="store_true",
        help="show stored progress without contacting the model",
    )
    mode.add_argument(
        "--force",
        action="store_true",
        help="discard unfinished work and rebuild even current indexes",
    )
    options = vars(parser.parse_args(argv))
    command = options.pop("command")
    if command is None:
        parser.print_help()
        return 0

    # Unwind the service or reindex context for Ctrl+C, Ctrl+Break and SIGTERM.
    interrupts = [signal.SIGTERM]
    if sys.platform == "win32":
        interrupts.append(signal.SIGBREAK)
    previous = {
        sig: signal.signal(sig, signal.default_int_handler) for sig in interrupts
    }
    try:
        if command == "reindex":
            from py_ontology._reindex import run
            from py_ontology.config import load_settings

            run(
                load_settings(config=options["config"], data_dir=options["data_dir"]),
                database=options["database"],
                force=options["force"],
                status_only=options["status"],
            )
            return 0
        service = OntologyService(**options)
        try:
            service.start()
        except BootstrapRequired:
            if not sys.stdin.isatty():
                raise
            email = service.settings.admin_email or input("Administrator email: ")
            password = getpass("Administrator password (12+ characters): ")
            if password != getpass("Confirm password: "):
                raise ValueError("Passwords do not match") from None
            service = OntologyService(
                **options, admin_email=email, admin_password=password
            )
        with service:
            print(
                f"Py-Ontology {__version__} (development) at {service.url}", flush=True
            )
            service.wait()
    except KeyboardInterrupt:
        if command == "reindex":
            print(
                "Reindex interrupted. Rerun without --force to resume.", file=sys.stderr
            )
            return 130
        return 0
    except EOFError:
        print("Administrator setup cancelled.", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as error:
        print(f"{parser.prog}: {error}", file=sys.stderr)
        return 1
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return 0
