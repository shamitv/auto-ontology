// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { useQuery } from '@tanstack/react-query';
import { semanticCompilationApi } from '@/api/settings';

export const Readiness = () => {
	const query = useQuery({
		queryKey: ['setup-status'],
		queryFn: semanticCompilationApi.getStatus,
		refetchInterval: 10000,
		staleTime: 0,
	});
	const status = query.data;
	return (
		<section className="mb-5 rounded-xl border border-divider bg-surface-default p-5 text-sm">
			<div className="flex items-center justify-between">
				<h2 className="font-semibold">Setup status</h2>
				<button
					type="button"
					className="text-link"
					onClick={() => query.refetch()}
					disabled={query.isFetching}
				>
					{query.isError ? 'Retry' : 'Refresh'}
				</button>
			</div>
			{query.isError ? (
				<p role="alert">Unable to check setup.</p>
			) : !status ? (
				<p>Checking…</p>
			) : (
				<>
					<p className="mt-2 text-secondary">
						{status.missing?.length
							? 'Required settings still missing — ' + status.missing.join(', ')
							: 'Required settings supplied'}
					</p>
					<dl className="mt-3 grid grid-cols-2 gap-1">
						{Object.entries(status.sources ?? {}).map(([source, state]) => (
							<div key={source} className="col-span-2 grid grid-cols-2 gap-1">
								<dt>{source}</dt>
								<dd>{state}</dd>
							</div>
						))}
						<dt>Compilation</dt>
						<dd>{status.compilation}</dd>
						<dt>Live queries</dt>
						<dd>{status.queryable ? 'Ready' : 'Unavailable'}</dd>
					</dl>
					{!status.worker_available && (
						<p className="mt-3 border-t border-divider pt-3 text-secondary">
							This development build saves settings and queues changes. Ingestion,
							compilation and live answers require workers planned for Phase 6.
						</p>
					)}
					{Object.values(status.sources ?? {}).includes('reindex required') && (
						<p>
							Stop the instance and run <code>py-ontology reindex</code> with its data
							directory.
						</p>
					)}
				</>
			)}
		</section>
	);
};
