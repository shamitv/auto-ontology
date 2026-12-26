# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Test both distributions in separate venvs, outside the checkout."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def runtime(prefix: Path, work: Path) -> tuple[Path, Path, dict[str, str]]:
    """Select absolute launchers and a minimal environment for the installed app."""
    windows = sys.platform == "win32"
    binary = prefix / ("Scripts" if windows else "bin")
    python = binary / ("python.exe" if windows else "python")
    cli = binary / ("py-ontology.exe" if windows else "py-ontology")
    env = {"PATH": str(binary), "HOME": str(work)}
    if windows:
        # Windows launchers need the system directory even with a private PATH.
        env.update(
            SYSTEMROOT=os.environ["SYSTEMROOT"],
            USERPROFILE=str(work),
            LOCALAPPDATA=str(work),
            TEMP=str(work),
            TMP=str(work),
        )
    return python, cli, env


def check(
    artifact: Path,
    work: Path,
    prefix: Path,
    *,
    locked: bool,
    browser: bool,
) -> None:
    python, cli, env = runtime(prefix, work)
    binary = python.parent
    print(
        f"Testing {artifact.name} with {platform.python_version()} on "
        f"{platform.system()} {platform.release()} {platform.machine()}",
        flush=True,
    )

    def run(*args: str) -> None:
        subprocess.run(args, check=True, cwd=work, env=env, timeout=900)

    if locked:
        # Developer mode for a machine with the uv cache populated. Only
        # preinstall the locked base closure. Never install this checkout.
        subprocess.run(
            [
                "uv",
                "sync",
                "--offline",
                "--locked",
                "--no-dev",
                "--no-install-project",
                "--python",
                sys.executable,
            ],
            cwd=ROOT,
            env={**os.environ, "UV_PROJECT_ENVIRONMENT": str(prefix)},
            check=True,
        )
        run(str(python), "-I", "-m", "ensurepip")
        if artifact.suffix == ".gz":
            subprocess.run(
                [
                    "uv",
                    "pip",
                    "install",
                    "--offline",
                    "--python",
                    str(python),
                    "hatchling",
                ],
                cwd=work,
                check=True,
            )
        flags = ["--no-index", "--no-build-isolation"]
    else:
        subprocess.run(
            [sys.executable, "-I", "-m", "venv", str(prefix)], cwd=work, check=True
        )
        flags = ["--index-url", "https://pypi.org/simple", "--timeout", "120"]
    for program in ("node", "pnpm", "git", "cc", "gcc", "docker", "podman"):
        if shutil.which(program, path=str(binary)):
            raise RuntimeError(
                f"Unexpected executable in runtime environment: {program}"
            )
    run(
        str(python),
        "-I",
        "-m",
        "pip",
        "--isolated",
        "--disable-pip-version-check",
        "install",
        "--no-cache-dir",
        *flags,
        str(artifact),
    )
    run(str(python), "-I", "-m", "pip", "check")
    run(str(cli), "--version")
    run(
        str(python), "-I", str(ROOT / "dev_tools/check_wheel.py"), str(work / "handoff")
    )
    run(str(python), "-I", str(ROOT / "dev_tools/check_workers.py"))
    if browser:
        subprocess.run(
            ["node", "scripts/check-standalone.mjs", str(python)],
            cwd=ROOT / "frontend",
            check=True,
            timeout=360,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument("--locked-offline", action="store_true")
    parser.add_argument("--browser", action="store_true")
    args = parser.parse_args()
    dist = args.dist.resolve()
    with TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        if work.is_relative_to(ROOT):
            raise RuntimeError("Use a temporary directory outside the checkout")
        for pattern in ("py_ontology-*.whl", "py_ontology-*.tar.gz"):
            (artifact,) = dist.glob(pattern)
            line = sha256(artifact.read_bytes()).hexdigest() + "  " + artifact.name
            if line not in (dist / "SHA256SUMS").read_text().splitlines():
                raise ValueError("Unexpected artifact digest")
            # Drop the first environment before reopening its data with
            # the other distribution. Only the private state survives.
            with TemporaryDirectory(dir=work) as stage:
                check(
                    artifact,
                    work,
                    Path(stage) / "venv",
                    locked=args.locked_offline,
                    browser=args.browser,
                )


if __name__ == "__main__":
    main()
