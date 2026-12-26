<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# NVIDIA 1.5.0 integration evidence

**20 December 2026 · Pre-integration review.** No integrated backend or
wheel has been verified. See the [implementation plan](README.md) for the
work required before accepting a candidate.

## Revisions and scope

| Reference | Reviewed commit | Relation to NVIDIA main |
| --- | --- | --- |
| NVIDIA `upstream/main` | [`a8bc7ccf`](https://github.com/NVIDIA/auto-ontology/commit/a8bc7ccff4cf03ab056126cd8ff90d9781a3b659) | Version 1.5.0 |
| Published fork `origin/main` | `af95c804` | 242 commits behind |
| Local `feat/pypi-package` | `91e5dab7` | 245 local commits and eight incoming |
| Common ancestor of local and NVIDIA tips | [`48dd4938`](https://github.com/NVIDIA/auto-ontology/commit/48dd4938aacaa8d8a80b87399cb5247abed94058) | Includes the 234 older changes missing from the fork |

The eight commits change 103 files. Both sides touched 31 of those files.
The dry runs below compare **each tip independently** with the same local
commit. The counts are cumulative. Repeat them after intervening edits.

| NVIDIA tip | Changes included through that point | Conflicted files |
| --- | --- | ---: |
| `c40efc17` | [Supplements](https://github.com/NVIDIA/auto-ontology/pull/1117), [mini-maps](https://github.com/NVIDIA/auto-ontology/pull/1082), [Snowflake](https://github.com/NVIDIA/auto-ontology/pull/1108), [MCP routing](https://github.com/NVIDIA/auto-ontology/pull/1081) | 0 |
| `49bbd8ea` | [Configurable embedding width](https://github.com/NVIDIA/auto-ontology/pull/919) | 1 |
| `8bb47f29` | [App chat memory](https://github.com/NVIDIA/auto-ontology/pull/1056) | 8 |
| `a8bc7ccf` | [Version bump and merge](https://github.com/NVIDIA/auto-ontology/pull/1130) | 10 |

Reproduce the comparison from a checkout containing the reviewed commits.
`git merge-tree` leaves the index and working files alone. Exit code 1
means Git found conflicts. Inspect the path list and conflict messages.

```sh
git rev-list --left-right --count 91e5dab7...a8bc7ccf
git diff --stat 91e5dab7...a8bc7ccf
git merge-tree --write-tree --name-only 91e5dab7 a8bc7ccf
```

## Conflict inventory

| Phase | Paths reported by Git |
| --- | --- |
| 2 | `auto_ontology/vdb/postgres.py` |
| 3 | `auto_ontology/dal/conversation_uploads.py`, `auto_ontology/server/conversation_uploads/service.py`, `helm/auto-ontology/values.yaml` |
| 3–4 | `auto_ontology/ingestion_service/__main__.py`, `auto_ontology/retrieval/text_to_sql/react/agent.py`, `auto_ontology/retrieval/text_to_sql/react/context.py`, `auto_ontology/server/chat/tests/test_worker.py` |
| 5 | `pyproject.toml`, `uv.lock` |

Two automatically combined files need explicit review. The agent request
in [state.py](../../../auto_ontology/retrieval/text_to_sql/state.py) gained
two declarations of `user_id` with different nullability. The
[frontend manifest](../../../frontend/package.json) moved to 1.5.0 while
the local root manifest started at 1.4.0. The
[package version test](../../../dev_tools/tests/test_package_version.py)
requires those versions to agree.

## Observed behavior before implementation

| Check | Result and limits |
| --- | --- |
| NVIDIA snapshot | All 802 tests in 26 changed Python test modules and 94 MCP tests passed. A fresh PostgreSQL upgrade and Alembic drift check passed on NVIDIA's schema alone. |
| Combined frontend | All 85 tests in 16 files passed and the standalone Vite build succeeded using installed local dependencies. This did not exercise an installed wheel. |
| PostgreSQL migration history | The combined migration directory returned both `65b67e67d05e` and `9551aa9edbb4`. The [startup check](../../../auto_ontology/dal/schema_version.py) expects one. |
| SQLite upgrade | [The catalog upgrade test](../../../auto_ontology/dal/tests/local/test_migrations.py) passed locally and failed against the combined metadata. The SQLite engine lacked `origin`, `source_version` and the PostgreSQL function `set_config`. |
| Vector dimensions | A PostgreSQL fixture with a three-dimensional vector returned one hit at width 3 and zero at width 4. The scoped delete at width 4 raised a mismatch and left one row behind. |
| Memory | A synthetic governed answer retained its value and SQL in NVIDIA's transcript builder. The local follow-up formatter kept only the question. An owner-scoped search probe failed because `SQLiteVDB` lacked `retrieval_within`. |
| Large integers | A synthetic nullable Snowflake result preserved `9007199254740993` in Python. The browser parser returned `9007199254740992`. |
| UI inspection | An unscoped Exploration link can miss an object beyond the 500-node limit. The upload dialog offers no scope choice for a filename present in two databases. Both cases still need browser regression tests. |

## Candidate verification

All implementation phases are pending. Append each run below with its date,
phase, exact commit, platform, fixture or starting schema, command, outcome
and remaining failures or skips. Include artifact hashes for installation
checks. Record the restored revision and control readbacks for rollback.
Keep this baseline intact so later runs can be compared with it.
