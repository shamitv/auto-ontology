# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Build packaged resources from the exact compressed source distributed to users."""

import argparse
from gzip import GzipFile
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import tomllib

ROOT = Path(__file__).resolve().parents[1]
NODE = "v24.23.0"
ROOT_FILES = {
    "LICENSE",
    "OPEN_SOURCE_NOTICE",
    "OPEN_SOURCE_NOTICE.license",
    "THIRD_PARTY_NOTICES.md",
    "index.html",
    "package.json",
    "pnpm-lock.yaml",
    "pnpm-workspace.yaml",
    "postcss.config.mjs",
    "tsconfig.json",
    "vite.config.ts",
}
TREES = {
    "standalone",
    "assets",
    "public",
    "app",
    "api",
    "auth",
    "common",
    "components",
    "constants",
    "contexts",
    "enums",
    "hooks",
    "lib",
    "types",
}


def inputs(root: Path) -> dict[str, bytes]:
    result = {}
    frontend = root / "frontend"
    paths = (
        subprocess.check_output(["git", "ls-files", "-z", "--", "."], cwd=frontend)
        .decode()
        .split("\0")
    )
    for path in sorted(filter(None, paths)):
        if path not in ROOT_FILES and Path(path).parts[0] not in TREES:
            continue
        if path.startswith(
            ("app/api/", "app/.well-known/", "app/oauth/", "lib/server/")
        ):
            continue
        source = frontend / path
        if (
            source.is_symlink()
            or not source.resolve().is_relative_to(frontend.resolve())
            or any(
                part.startswith(".") or part == "node_modules"
                for part in Path(path).parts
            )
            or source.suffix.lower()
            in {
                ".pem",
                ".key",
                ".map",
                ".p8",
                ".p12",
                ".sqlite",
                ".sqlite3",
                ".db",
                ".duckdb",
                ".env",
            }
            or any(part in {"out", "dist", "__pycache__"} for part in Path(path).parts)
        ):
            raise ValueError(f"Unsafe frontend input: {path}")
        result[path] = source.read_bytes()
    return result


def archive(files: dict[str, bytes], version: str) -> bytes:
    out = BytesIO()
    with (
        GzipFile(fileobj=out, mode="wb", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w") as tar,
    ):
        for path, data in sorted(files.items()):
            info = tarfile.TarInfo(f"frontend-{version}/{path}")
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, BytesIO(data))
    return out.getvalue()


def hashes(root: Path) -> dict[str, str]:
    if root.is_symlink() or any(path.is_symlink() for path in root.rglob("*")):
        raise ValueError("Linked browser resources are not supported")
    return {
        path.relative_to(root).as_posix(): sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".vite" not in path.parts
    }


def version_of(root: Path) -> str:
    return tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]


def verify(root: Path) -> None:
    package = root / "py_ontology"
    version = version_of(root)
    src = package / "sources"
    path = src / f"frontend-{version}.tar.gz"
    if src.is_symlink() or set(hashes(src)) != {path.name, "manifest.json"}:
        raise ValueError("Missing or unexpected UI source files")
    manifest = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    if (
        version != manifest["version"]
        or sha256(path.read_bytes()).hexdigest() != manifest["source_sha256"]
    ):
        raise ValueError("Mismatched UI source archive")
    if (root / ".git").exists() and (root / "frontend").is_dir():
        if path.read_bytes() != archive(inputs(root), version):
            raise ValueError("Frontend changed after the UI build")
    assets = hashes(package / "static")
    if (
        manifest["assets"] != assets
        or "index.html" not in assets
        or "third-party-licenses.json" not in assets
        or not any(name.endswith(".js") for name in assets)
    ):
        raise ValueError("Missing or stale browser resources")


def build(root: Path, *, offline: bool = False, compare: bool = False) -> None:
    version = version_of(root)
    snapshot = inputs(root)
    pkg = json.loads(snapshot["package.json"])
    node = subprocess.check_output(["node", "--version"], text=True).strip()
    pnpm = subprocess.check_output(
        ["pnpm", "--version"], cwd=root / "frontend", text=True
    ).strip()
    if (
        pkg["version"] != version
        or pkg["packageManager"] != "pnpm@" + pnpm
        or node != NODE
    ):
        raise ValueError(
            f"Use Node {NODE}, {pkg['packageManager']} and UI version {version}"
        )
    package = root / "py_ontology"
    with TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp)
        src = stage / "sources"
        src.mkdir()
        path = src / f"frontend-{version}.tar.gz"
        path.write_bytes(archive(snapshot, version))
        with tarfile.open(path) as tar:
            tar.extractall(stage, filter="data")
        project = stage / f"frontend-{version}"
        subprocess.run(
            [
                "pnpm",
                "install",
                "--frozen-lockfile",
                "--ignore-scripts",
                *(["--offline"] if offline else []),
            ],
            cwd=project,
            check=True,
        )
        subprocess.run(["pnpm", "run", "build:standalone"], cwd=project, check=True)
        output = project / "out"
        assets = hashes(output)
        chunks = json.loads(
            (output / ".vite/manifest.json").read_text(encoding="utf-8")
        )
        for chunk in chunks.values():
            for name in [
                chunk["file"],
                *chunk.get("css", []),
                *chunk.get("assets", []),
            ]:
                if name not in assets:
                    raise ValueError(f"Missing UI chunk {name}")
        manifest = {
            "version": version,
            "revision": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=root, text=True
            ).strip(),
            "node": node,
            "pnpm": pnpm,
            "source_sha256": sha256(path.read_bytes()).hexdigest(),
            "assets": assets,
        }
        (src / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        if compare:
            verify(root)
            if hashes(package / "static") != assets:
                raise ValueError("Rebuilt assets differ")
        else:
            shutil.copytree(
                output, stage / "static", ignore=shutil.ignore_patterns(".vite")
            )
            for folder in ("static", "sources"):
                old = package / folder
                if old.exists():
                    old.rename(stage / ("old-" + folder))
                (stage / folder).rename(old)
            verify(root)
        print(f"Verified {len(assets)} assets and {path.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    build(ROOT, offline=args.offline, compare=args.compare)
