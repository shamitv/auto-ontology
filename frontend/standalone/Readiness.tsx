// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { Link } from 'react-router-dom';
import { documentationApi } from '@/api/documentation';
import { useModels } from './useModels';
import { useMutation, useQuery } from '@tanstack/react-query';
import { semanticCompilationApi } from '@/api/settings';
import { RelationshipReviews } from './RelationshipReviews';

export const Readiness = ({ showReviews = false }: { showReviews?: boolean }) => {
	const query = useQuery({
		queryKey: ['setup-status'],
		queryFn: semanticCompilationApi.getStatus,
		refetchInterval: 2000,
		staleTime: 0,
	});
	const status = query.data;
	const dictionaries = useQuery({
		queryKey: ['documentation', 'sources', true],
		queryFn: documentationApi.sources,
		refetchInterval: 4000,
		enabled: showReviews,
	});
	const docs = showReviews && !dictionaries.isError ? (dictionaries.data?.sources ?? []) : [];
	const config = useModels();
	const endpoints = [
		...new Set(
			Object.values(config.data?.roles ?? {})
				.filter((value) => value.enabled)
				.map((value) => value.endpoint),
		),
	];
	const action = useMutation({
		mutationFn: ({ name, operation }: { name: string; operation: 'retry' | 'reindex' }) =>
			semanticCompilationApi.run(operation, name),
		onSuccess: () => query.refetch(),
	});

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
								<dt className="break-words">{source}</dt>
								<dd className="flex flex-wrap justify-between gap-2">
									{state}
									{!docs.some(
										(d) => d.name === source && d.state === 'documentation',
									) &&
										!status.missing?.length &&
										([
											'ready',
											'reindex required',
											'index incomplete',
											'indexing failed',
											'indexing timed out',
										].includes(state) ? (
											<button
												type="button"
												className="text-link"
												disabled={action.isPending}
												onClick={() =>
													action.mutate({
														name: source,
														operation: 'reindex',
													})
												}
											>
												Reindex
											</button>
										) : (
											(state.endsWith(' failed') ||
												state.endsWith(' timed out')) &&
											state !== 'configuration failed' && (
												<button
													type="button"
													className="text-link"
													disabled={action.isPending}
													onClick={() =>
														action.mutate({
															name: source,
															operation: 'retry',
														})
													}
												>
													Retry
												</button>
											)
										))}
								</dd>
								{showReviews && (
									<dd className="col-span-2 text-secondary">
										{docs
											.filter((d) => d.name === source)
											.map((d) => (
												<div key={d.name}>
													Documentation ·{' '}
													{!d.enabled
														? 'disabled'
														: d.state === 'documentation'
															? 'drafting'
															: d.documentation_error ||
																d.progress?.status ||
																'waiting for index'}
													{d.progress?.processed != null && (
														<> · {d.progress.processed} objects</>
													)}{' '}
													{d.progress?.error?.replaceAll('_', ' ')}
													{d.last_documented && (
														<>
															{' '}
															· Last completed{' '}
															{new Date(
																d.last_documented,
															).toLocaleString()}
														</>
													)}{' '}
													<Link
														className="text-link"
														to={
															'/documentation?database=' +
															encodeURIComponent(source)
														}
													>
														Review or refresh
													</Link>
												</div>
											))}
										{dictionaries.data &&
											!docs.some((d) => d.name === source) && (
												<span>
													Automatic documentation requires SQLite.
												</span>
											)}
									</dd>
								)}
								{showReviews && state === 'ready' && (
									<dd className="col-span-2 min-w-0">
										<RelationshipReviews source={source} />
									</dd>
								)}
							</div>
						))}
						<dt>Compilation</dt>
						<dd>{status.compilation}</dd>
						<dt>Live queries</dt>
						<dd>{status.queryable ? 'Ready' : 'Unavailable'}</dd>
					</dl>
					{action.isError && (
						<p role="alert">
							Unable to start the job. Check the source and refresh its status.
						</p>
					)}
					<div className="mt-3 border-t border-divider pt-3 text-secondary">
						<p>
							Ingestion starts automatically when setup is complete. Model services
							may receive schema details, sample values, questions and query results.
							Use trusted endpoints and read-only database accounts.
						</p>
						{endpoints.length > 0 && (
							<ul className="mt-2 list-inside list-disc break-all">
								{endpoints.map((url) => (
									<li key={url}>{url}</li>
								))}
							</ul>
						)}
						{config.isError && <p role="alert">Unable to list model endpoints.</p>}
					</div>
				</>
			)}
		</section>
	);
};
