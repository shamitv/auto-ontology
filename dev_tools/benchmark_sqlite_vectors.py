# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Measure disk-backed local cosine retrieval using reproducible synthetic vectors.

Run once per size to measure peak process RSS independently. No warehouse,
PostgreSQL catalog or remote model is used.
"""

import argparse
import json
from pathlib import Path
import resource
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

from auto_ontology.dal import session
from auto_ontology.utils.embedding import EmbedParams
from auto_ontology.vdb import DATA_VDB_COLLECTION
from auto_ontology.vdb.profile import Profile
from auto_ontology.vdb.sqlite import SQLiteVDB
from py_ontology._storage import open_storage


def benchmark(directory: Path, count: int, dimensions: int) -> None:
    rng = np.random.default_rng(20261217)
    profile = Profile.from_params(
        EmbedParams("synthetic", "https://example.invalid/v1"), dimensions
    )
    with open_storage(directory) as engine:
        index = SQLiteVDB(DATA_VDB_COLLECTION, profile)
        for first in range(0, count, 256):
            samples = rng.standard_normal(
                (min(256, count - first), dimensions), dtype=np.float32
            )
            index.run(
                [
                    {
                        "text": f"warehouse {i % 5} table {i}",
                        "metadata": {
                            "id": str(i),
                            "database_name": f"source-{i % 5}",
                            "schema_name": "public",
                            "label": "Table" if i % 2 else "Column",
                            "embedding": vector,
                        },
                    }
                    for i, vector in enumerate(samples, start=first)
                ],
                upsert=True,
            )
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
        size = (directory / "ontology.sqlite3").stat().st_size
        queries = rng.standard_normal((6, dimensions), dtype=np.float32)
        for filtered in (True, False):
            where = (
                {"database_name": "source-0", "label": "Table"} if filtered else None
            )
            candidates = session.store().query_read(
                "SELECT count(*) AS n FROM app_vector v JOIN app_vector_generation g ON v.generation_id=g.id"
                + (
                    " WHERE g.database_name='source-0' AND v.label='Table'"
                    if filtered
                    else ""
                )
            )[0]["n"]
            timings = []
            for query in queries:
                start = perf_counter()
                (hits,) = index.retrieval([query], top_k=10, where=where)
                timings.append((perf_counter() - start) * 1000)
                assert len(hits) == min(10, candidates)
                if where:
                    assert all(
                        hit["metadata"]["database_name"] == "source-0"
                        and hit["metadata"]["label"] == "Table"
                        for hit in hits
                    )
            print(
                json.dumps(
                    dict(
                        count=count,
                        dimensions=dimensions,
                        filtered=filtered,
                        candidates=candidates,
                        median_ms=round(median(timings[1:]), 2),
                        peak_rss_mib=round(
                            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1
                        ),
                        db_mib=round(size / 2**20, 2),
                    )
                ),
                flush=True,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("count", type=int, choices=(1000, 10000, 100000))
    parser.add_argument("--dimensions", type=int, default=2048)
    parser.add_argument(
        "--parent",
        type=Path,
        default=Path.cwd(),
        help="parent directory for the temporary instance",
    )
    args = parser.parse_args()
    with TemporaryDirectory(dir=args.parent) as directory:
        benchmark(Path(directory), args.count, args.dimensions)


if __name__ == "__main__":
    main()
