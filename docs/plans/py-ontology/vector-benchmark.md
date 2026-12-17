<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# SQLite vector search benchmark

The [Phase 3](implementation-plan.md#phase-3-replace-pgvector-with-local-retrieval)
benchmark measures one exact top-10 cosine search over 2,048-dimensional
vectors in a disk-backed SQLite instance. At 100,000 rows, filtering to
10,000 candidates reduced median latency from 910 ms to 97 ms. Process
memory stayed around 115 MiB across all three sizes. Plan for search time
to grow with the number of matching rows.

| Vectors | Full scan (ms) | Filtered candidates | Filtered search (ms) | Peak RSS (MiB) | SQLite file (MiB) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 10.42 | 100 | 1.30 | 114.5 | 9.65 |
| 10,000 | 93.70 | 1,000 | 12.56 | 113.3 | 87.08 |
| 100,000 | 909.68 | 10,000 | 97.32 | 115.2 | 861.18 |

## Reproduce on Linux

Run the [benchmark](../../../dev_tools/benchmark_sqlite_vectors.py) from
the repository root. Each invocation creates and removes a temporary
instance. Use `--parent` to select a filesystem with room for the database
and its write-ahead log.

```bash
for size in 1000 10000 100000
do
    uv run --locked python -m dev_tools.benchmark_sqlite_vectors "$size"
done
```

Measurements used Linux x86-64, an Intel Core i3-13100T, CPython 3.12.16
and NumPy 2.5.2. Each size ran in a fresh process. The script generates
seeded random float32 vectors and short synthetic metadata across five
sources and two labels. The filter selects tables in one source. Both
runs discard a warm-up and report the median of five distinct queries.
Timing includes filtering, scoring in batches of 512 and fetching the
winning records. Queries arrive as vectors, so endpoint latency is excluded.

Peak RSS covers setup, writes and both searches. File size is measured
after checkpointing and truncating the write-ahead log. A rebuild needs
additional space while the old and staged generations coexist. Longer
documents and different storage, cache or concurrency conditions can change
these measurements.
