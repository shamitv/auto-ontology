# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Build and audit the exact distributions handed to the protected TestPyPI job."""

import argparse
from email.parser import BytesParser
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import tomllib
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import urlopen
from zipfile import ZipFile

from packaging.requirements import Requirement

from dev_tools import build_ui

ROOT = build_ui.ROOT
VERSION = build_ui.version_of(ROOT)
STEM = f"py_ontology-{VERSION}"
FILES = (STEM + "-py3-none-any.whl", STEM + ".tar.gz")
DIST_INFO = STEM + ".dist-info/"
LICENSES = {"LICENSE", "THIRD_PARTY_NOTICES.md", "OPEN_SOURCE_NOTICE"}
FILE_LIMIT = 100_000_000
PROJECT_LIMIT = 10_000_000_000
TEST = "test.pypi.org"
PROD = "pypi.org"


def require(valid: bool, message: str) -> None:
    if not valid:
        raise ValueError(message)


def check_name(path: str) -> None:
    parts = path.split("/")
    require(
        not any(s in ("", ".", "..", "node_modules", "__pycache__") for s in parts)
        and not any(s.startswith(".") for s in parts if s != ".gitignore")
        and "\\" not in path
        and ":" not in path
        and PurePosixPath(path).suffix.lower()
        not in {
            ".pem",
            ".key",
            ".p8",
            ".p12",
            ".pyc",
            ".sqlite",
            ".sqlite3",
            ".db",
            ".duckdb",
            ".map",
        },
        f"Unsafe archive path {path}",
    )


def unpack_sdist(path: Path) -> dict[str, bytes]:
    data = {}
    with tarfile.open(path, "r:gz") as src:
        for item in src:
            require(
                item.isfile() and item.name.startswith(STEM + "/"),
                "Invalid sdist member",
            )
            name = item.name.split("/", 1)[1]
            check_name(name)
            require(name not in data, f"Duplicate source {name}")
            data[name] = src.extractfile(item).read()
    return data


def unpack_wheel(path: Path) -> dict[str, bytes]:
    data = {}
    with ZipFile(path) as wheel:
        for item in wheel.infolist():
            name = item.filename
            check_name(name)
            require(
                name not in data and not stat.S_ISLNK(item.external_attr >> 16),
                f"Invalid wheel member {name}",
            )
            data[name] = wheel.read(item)
    return data


def metadata(raw: bytes) -> None:
    info = BytesParser().parsebytes(raw)
    require(
        info["Name"] == "py-ontology" and info["Version"] == VERSION,
        "Wrong project or version",
    )
    requires = info.get_all("Requires-Dist", [])
    require(
        bool(requires) and all(Requirement(s).url is None for s in requires),
        "Missing dependencies or direct reference",
    )
    require(
        set(info.get_all("License-File", [])) == LICENSES,
        "Missing license declarations",
    )


def revision() -> str:
    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    require(
        not git("status", "--porcelain", "--untracked-files=all"),
        "Commit changes before building a release",
    )
    return git("rev-parse", "HEAD")


def audit(folder: Path) -> str:
    """Compare all package files, including migrations and the nested browser archive."""
    commit = revision()
    files = {
        p.name for p in folder.iterdir() if p.name not in {".gitignore", "SHA256SUMS"}
    }
    require(files == set(FILES), "Expected exactly the candidate wheel and sdist")
    checksums = ""
    for name in FILES:
        file = folder / name
        require(
            file.is_file()
            and not file.is_symlink()
            and file.stat().st_size <= FILE_LIMIT,
            f"Invalid artifact or size limit exceeded for {name}",
        )
        checksums += sha256(file.read_bytes()).hexdigest() + "  " + name + "\n"
    src = unpack_sdist(folder / FILES[1])
    wheel = unpack_wheel(folder / FILES[0])
    metadata(src["PKG-INFO"])
    metadata(wheel[DIST_INFO + "METADATA"])
    project = tomllib.loads(src["pyproject.toml"].decode())
    expected = tomllib.loads((ROOT / "pyproject.toml").read_text())
    expected["tool"]["uv"].pop("index", None)
    require(project == expected, "Unexpected sdist configuration")
    for req in project["build-system"]["requires"]:
        require(Requirement(req).url is None, "Direct build dependency")
    for name in LICENSES:
        require(
            wheel[DIST_INFO + "licenses/" + name]
            == src[name]
            == (ROOT / name).read_bytes(),
            f"Mismatched notice {name}",
        )
    tracked = (
        subprocess.check_output(
            [
                "git",
                "ls-files",
                "-z",
                "--",
                "auto_ontology",
                "py_ontology",
                "alembic",
                "alembic.ini",
            ],
            cwd=ROOT,
        )
        .decode()
        .split("\0")
    )
    runtime = {n for n in tracked if n and "tests" not in Path(n).parts}
    manifest_path = "py_ontology/sources/manifest.json"
    manifest = json.loads(src[manifest_path])
    require(
        manifest["revision"] == commit and manifest["version"] == VERSION,
        "Stale UI revision",
    )
    archive = f"py_ontology/sources/frontend-{VERSION}.tar.gz"
    snapshot = build_ui.inputs(ROOT)
    require(
        src[archive] == build_ui.archive(snapshot, VERSION)
        and manifest["source_sha256"] == sha256(src[archive]).hexdigest(),
        "Mismatched UI source snapshot",
    )
    require(
        manifest["node"] == build_ui.NODE
        and "pnpm@" + manifest["pnpm"]
        == json.loads(snapshot["package.json"])["packageManager"],
        "Unpinned frontend tools",
    )
    require(
        snapshot["THIRD_PARTY_NOTICES.md"] == src["THIRD_PARTY_NOTICES.md"],
        "Stale UI notices",
    )
    assets = manifest["assets"]
    require(
        {"index.html", "third-party-licenses.json"} <= assets.keys(),
        "Missing UI or notices",
    )
    for name, digest in assets.items():
        path = "py_ontology/static/" + name
        require(sha256(src[path]).hexdigest() == digest, f"Incorrect asset hash {path}")
    notices = json.loads(src["py_ontology/static/third-party-licenses.json"])
    require(
        bool(notices)
        and all(
            row["name"] and row["version"] and row["identifier"] for row in notices
        ),
        "Incomplete browser license metadata",
    )
    generated = {manifest_path, archive} | {"py_ontology/static/" + n for n in assets}
    extra = {
        ".gitignore",
        "dev_tools/ui_hook.py",
        "dev_tools/build_ui.py",
        project["project"]["readme"],
    }
    require(
        set(src)
        == runtime | generated | extra | LICENSES | {"PKG-INFO", "pyproject.toml"},
        "Missing or unexpected sdist files",
    )
    for name in runtime | extra:
        require(
            src[name] == (ROOT / name).read_bytes(),
            f"Unexpected source contents {name}",
        )
    payload = {
        name.removeprefix("auto_ontology/_postgres/"): data
        for name, data in wheel.items()
        if not name.startswith(DIST_INFO)
    }
    require(
        payload == {key: src[key] for key in runtime | generated},
        "Wheel contents differ from sdist",
    )
    allowed = {"METADATA", "WHEEL", "RECORD", "entry_points.txt"} | {
        "licenses/" + name for name in LICENSES
    }
    require(
        len(wheel) == len(payload) + len(allowed)
        and all(DIST_INFO + n in wheel for n in allowed),
        "Unexpected wheel metadata",
    )
    print(
        f"Verified {commit} with {len(assets)} UI assets and {len(notices)} browser notices"
    )
    return checksums


def build(folder: Path, offline: bool) -> None:
    revision()
    build_ui.build(ROOT, offline=offline)
    build_ui.build(ROOT, offline=True, compare=True)
    folder.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)

        def package(source: Path, target: Path, kind: str) -> None:
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-m",
                    "build",
                    "--no-isolation",
                    "--" + kind,
                    "--outdir",
                    str(target),
                    str(source),
                ],
                cwd=work,
                env=None
                if source == ROOT
                else {"HOME": tmp, "PATH": str(work / "empty")},
                check=True,
            )

        package(ROOT, folder, "sdist")
        package(ROOT, folder, "wheel")
        hashes = audit(folder)
        # Only extract the checked regular files. The new interpreter sees
        # neither the checkout nor any executables on PATH.
        with tarfile.open(folder / FILES[1]) as archive:
            archive.extractall(work, filter="data")
        rebuilt = work / "rebuilt"
        package(work / STEM, rebuilt, "wheel")
        require(
            unpack_wheel(folder / FILES[0]) == unpack_wheel(rebuilt / FILES[0]),
            "Wheel built from sdist differs",
        )
    subprocess.run(
        [
            sys.executable,
            "-m",
            "twine",
            "check",
            "--strict",
            *(str(folder / n) for n in FILES),
        ],
        check=True,
    )
    (folder / "SHA256SUMS").write_text(hashes)
    print(hashes, end="")


def check_index(folder: Path, host: str, *, uploaded: bool) -> None:
    """Public records check collisions and size, never authority to publish."""
    try:
        with urlopen(f"https://{host}/pypi/py-ontology/json", timeout=30) as response:
            releases = json.load(response)["releases"]
    except HTTPError as error:
        if error.code != 404:
            raise
        releases = {}
        print(
            f"{host} has no public record. Verify pending publisher in the protected environment."
        )
    size = sum(f["size"] for release in releases.values() for f in release)
    if not uploaded:
        require(VERSION not in releases, f"Version already exists on {host}")
        require(
            size + sum((folder / name).stat().st_size for name in FILES)
            <= PROJECT_LIMIT,
            f"Project size limit on {host}",
        )
        return
    records = releases.get(VERSION, [])
    require(
        len(records) == 2 and {r["filename"] for r in records} == set(FILES),
        "Expected both TestPyPI files",
    )
    for record in records:
        path = folder / record["filename"]
        url = urlsplit(record["url"])
        require(
            url.scheme == "https"
            and url.hostname
            in {"test-files.pythonhosted.org", "files.pythonhosted.org"}
            and not record["yanked"],
            "Unexpected TestPyPI file",
        )
        with urlopen(url.geturl(), timeout=60) as response:
            content = response.read(FILE_LIMIT + 1)
        require(
            sha256(content).hexdigest() == record["digests"]["sha256"]
            and content == path.read_bytes(),
            "TestPyPI bytes differ",
        )
        # Subsequent installs use the verified download, without exposing
        # dependency resolution to the test index.
        path.write_bytes(content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["build", "verify", "preflight", "download-test"]
    )
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    folder = args.dist.resolve()
    if args.action == "build":
        build(folder, args.offline)
        return
    require(
        audit(folder) == (folder / "SHA256SUMS").read_text(),
        "Recorded checksums differ",
    )
    if args.action == "preflight":
        for host in (TEST, PROD):
            check_index(folder, host, uploaded=False)
    elif args.action == "download-test":
        check_index(folder, TEST, uploaded=True)


if __name__ == "__main__":
    main()
