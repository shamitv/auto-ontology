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


def _add_model_flags(parser: argparse.ArgumentParser, prefix: str) -> None:
    parser.add_argument(
        f"--{prefix}-endpoint",
        metavar="URL",
        help=f"{prefix} API base URL (supply --{prefix}-model when changing URLs)",
    )
    parser.add_argument(
        f"--{prefix}-model",
        metavar="ID",
        help=f"{prefix} model ID at the CLI, environment or TOML endpoint",
    )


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
    _add_model_flags(start, "reasoning")
    _add_model_flags(start, "embed")
    reindex = commands.add_parser(
        "reindex",
        help="rebuild or resume local vector indexes for a stopped instance",
        description="Run as the instance owner with the service stopped. Compatible unfinished builds resume automatically.",
    )
    reindex.add_argument("--config", help="path to a TOML configuration file")
    reindex.add_argument("--data-dir", help="existing private instance directory")
    reindex.add_argument("--database", help="limit work to one catalog database")
    _add_model_flags(reindex, "embed")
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
    # Reject keys before argparse can echo a secret as an invalid subcommand.
    argv = sys.argv[1:] if argv is None else argv
    if any(
        arg.startswith("--") and arg.partition("=")[0].endswith("-api-key")
        for arg in argv
    ):
        parser.error(
            "unrecognized API key flag. Supply API keys through the environment."
        )
    options = vars(parser.parse_args(argv))
    command = options.pop("command")
    if command is None:
        parser.print_help()
        return 0

    models = {}
    for role, prefix in (("reasoning", "reasoning"), ("embedding", "embed")):
        fields = {
            field: value
            for field in ("endpoint", "model")
            if (value := options.pop(f"{prefix}_{field}", None)) is not None
        }
        if fields:
            models[role] = fields
    if models:
        options["_cli_models"] = models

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

            database = options.pop("database")
            force = options.pop("force")
            status_only = options.pop("status")
            run(
                load_settings(**options),
                database=database,
                force=force,
                status_only=status_only,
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
