<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Verify a Py-Ontology release candidate

Phase 7 prepares one wheel and one source distribution. It can stage those
same bytes on TestPyPI. Production publication belongs to Phase 8.

## Platform coverage

Build once on GitHub-hosted Ubuntu and test the same archives on each
platform. The [candidate workflow](../../../.github/workflows/py-ontology-candidate.yml)
uses the same installation matrix for dry runs and TestPyPI staging.

| Platform | CPython | Checks on both archives | Required for staging |
| --- | --- | --- | --- |
| Linux x86-64 | 3.12 and 3.13 | Install, service, workers and Chromium | Yes |
| macOS | 3.12 and 3.13 | Install, service, workers and Chromium | No, advisory |
| Native Windows x86-64 | 3.12 and 3.13 | Install, service, workers and Chromium | No, advisory |
| WSL 2 | 3.12 or 3.13 | Optional manual Linux checks | No |

The macOS and Windows jobs run independently of the upload job. A failure
or delay in either job does not block staging. No self-hosted runner is
required. Record results by platform and interpreter. All jobs install the
same `py3-none-any` wheel and sdist. Pip resolves the native dependencies
for each platform, including `pywin32` only on Windows.

## Build from a clean commit

Use Linux x86-64, Python 3.12, Node.js 24.23.0 and pnpm 10.34.3.
Keep credentials and instance directories outside the checkout. Use a fresh
output directory or move earlier versions out of `dist/`. The build rejects
a dirty checkout and unexpected distribution files.

```sh
tools="$(mktemp -d)"
python3.12 -m venv "$tools"
. "$tools/bin/activate"
python -m pip install build==1.6.1 hatchling==1.33.0 twine==7.0.0
python -m dev_tools.release_candidate build
python -m dev_tools.release_candidate verify
python -m dev_tools.release_candidate preflight
```

Use an ignored or external virtual environment. With the pnpm store
populated, add `--offline` to the build command. The
[builder](../../../dev_tools/release_candidate.py) performs two isolated
browser builds from the normalized nested source archive. It checks the
pinned tools, source revision, asset hashes, browser dependency licenses,
notice copies, Python resources, dependency metadata and migration files.
It also compares the direct wheel with a separate build made from the
sdist in a temporary directory with an empty executable search path.
Both artifacts must pass `twine check --strict`.

Retain `dist/SHA256SUMS` beside the two archives. The preflight checks
published versions and the default [file and project size limits](https://docs.pypi.org/project-management/storage-limits/)
on both indexes. It cannot establish ownership or reserve the project name.

## Exercise the distributions

On Linux or macOS, install the browser harness once. Node.js runs the test driver
outside the application's virtual environment.

```sh
(cd frontend && pnpm install --frozen-lockfile --ignore-scripts && pnpm exec playwright install chromium)
python3.12 dev_tools/check_install.py --browser
python3.13 dev_tools/check_install.py --browser
```

The [installer](../../../dev_tools/check_install.py) runs pip against the
local artifacts with the production PyPI index for dependencies. Each
installation starts in a separate empty virtual environment outside the
checkout. The application's PATH contains only the environment's `bin`
directory or `Scripts` on Windows. A fresh install must pass `pip check`.
Developers can add `--locked-offline` to reuse the uv cache after syncing the base
dependencies for that interpreter and caching Hatchling. Report this mode
separately from independent public dependency resolution.

The checks exercise sign-in, permissions, SQLite upgrades, vector rebuild
interruption and recovery, compilation interruption, cancellation, source
failures, model editing, native YAML round trips, search and chat. The second
installation opens the previous installation's state and restores an
upgrade backup to another private directory. The Chromium test signs in,
configures the instance, edits a glossary entry, checks viewer permissions
and asks a question. Run the [repository suite](../../../.github/workflows/ci-python.yml)
as well for the connector contracts, web isolation and lifecycle tests.
PostgreSQL in that suite is a test fixture for the existing deployment.
The standalone installation checks use SQLite.

### Reproduce the optional checks

Copy the original wheel, sdist and `SHA256SUMS` into `dist/` in a checkout
of the same commit. Each command checks the hashes before installation.

On macOS, use the commands above. On native Windows, run the following in
PowerShell with the temporary directory on local NTFS storage.

```powershell
Push-Location frontend
pnpm install --frozen-lockfile --ignore-scripts
pnpm exec playwright install chromium
Pop-Location
py -3.12 dev_tools/check_install.py --browser
py -3.13 dev_tools/check_install.py --browser
```

For a local check without Chromium, omit `--browser` and the frontend
setup. Both archives still run the service and worker checks.

For optional WSL 2 coverage, run the Linux commands inside the distribution.
Keep instance data on its Linux filesystem so owner-only permissions and
file locking work as expected.

## Check a live model

Use a fresh virtual environment containing the exact candidate wheel.
Set `REASONING_ENDPOINT`, `REASONING_MODEL`, `EMBED_ENDPOINT` and
`EMBED_MODEL` in the test process. Supply `REASONING_API_KEY` and
`EMBED_API_KEY` only if required. Use trusted endpoints. The following
test sends Chinook schema details, prompts and sample values to them.

```sh
python -I dev_tools/check_live.py
```

The [live check](../../../dev_tools/check_live.py) creates a new temporary
instance, loads the public Chinook fixture and asks three questions. It
checks returned rows, replays generated SQL against a read-only source,
checks the numbers and artist in the answer text and verifies unchanged
source bytes. Compare with the [reference queries](implementation-plan.md#release-checks).
Record the commit, distribution hashes, interpreter, platform, model IDs,
answers and SQL in the release evidence. Keep keys and private addresses
out of the evidence. Report which connectors ran against real services.

## Stage through a protected workflow

The workflow is manual. The default run builds and tests without uploading
to an index. Before enabling the TestPyPI option, the release owner must
complete these steps.

1. Confirm control of `py-ontology` on both indexes. For a new project,
   review the [name rules](https://docs.pypi.org/project-management/choosing-a-name/)
   and the [pending publisher process](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/).
   A 404 alone gives no assurance the name can be claimed.
2. Configure a protected GitHub `testpypi` environment with required
   reviewers. Restrict deployments to protected `py-ontology-v*` tags.
   Register the exact repository owner, repository, workflow filename
   `py-ontology-candidate.yml` and environment on
   [TestPyPI](https://test.pypi.org/manage/account/publishing/).
   Keep production credentials and production upload permissions separate.
3. Dispatch with the TestPyPI option on the protected tag matching the
   package version. Review both Linux Python runs, the live check, existing
   repository CI, notices and `SHA256SUMS` before approving the environment.
   Only the upload job gets OIDC permission. It uses
   [Trusted Publishing](https://packaging.python.org/en/latest/guides/publishing-package-distribution-releases-using-github-actions-ci-cd-workflows/)
   and downloads the already built artifacts without checking out source.
4. The final job downloads the two versioned TestPyPI files, checks their
   digests against the index and their bytes against the original candidate,
   then installs those downloads on both Python versions. Dependencies
   still resolve exclusively from production PyPI. To repeat the check with
   the original candidate present, use `python -m dev_tools.release_candidate download-test`
   and rerun the installation commands.

Stop on an artifact mismatch, a missing or failed required check, or an
ownership question. Preserve the reviewed artifacts and their hashes for
the separate production decision.
