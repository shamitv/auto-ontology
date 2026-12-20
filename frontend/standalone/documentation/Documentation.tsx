// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { documentationApi } from '@/api/documentation';
import type { DocumentationItem, DocumentationSource } from '@/types/documentation';
import { Concepts } from './Concepts';
import { Controls } from './Controls';
import { Evidence } from './Evidence';
import { missing, nameOf, needsReview, Review, Status } from './Review';

const running = (source: DocumentationSource) =>
	source.state.startsWith('pending') ||
	['ingestion', 'compilation', 'documentation', 'indexing', 'starting chat'].includes(
		source.state,
	);
const order = (item: DocumentationItem) => {
	if (!needsReview(item)) return 5;
	if (item.status === 'stale' || item.status === 'contradicted' || missing(item)) return 0;
	if (item.status === 'unresolved' || item.status === 'withheld') return 1;
	if (item.kind === 'rule') return 2;
	return 3;
};
const byName = (a: DocumentationItem, b: DocumentationItem) => nameOf(a).localeCompare(nameOf(b));

const Dictionary = ({ source, admin }: { source: DocumentationSource; admin: boolean }) => {
	const client = useQueryClient();
	const [query, setQuery] = useState('');
	const [view, setView] = useState('All entries');
	const [selected, setSelected] = useState<string>();
	const busy = running(source);
	const dictionary = useQuery({
		queryKey: ['documentation', 'dictionary', source.name, admin, source.state],
		queryFn: () => documentationApi.dictionary(source.name),
		staleTime: 0,
		refetchInterval: busy && admin ? 5000 : false,
	});
	const refresh = () => client.invalidateQueries({ queryKey: ['documentation'] });
	const decision = useMutation({
		mutationFn: documentationApi.decide,
		retry: false,
		onSuccess: () => client.invalidateQueries({ queryKey: ['quick-view'] }),
		onSettled: refresh,
	});
	// A permission change may leave a previous successful response in the cache.
	const items = dictionary.isError ? [] : (dictionary.data?.items ?? []);
	const run = dictionary.isError ? null : dictionary.data?.run;
	const filters: Record<string, (item: DocumentationItem) => boolean> = {
		'All entries': () => true,
		Tables: (item) => item.kind === 'table',
		Columns: (item) => item.kind === 'column',
	};
	if (admin) {
		filters['Needs review'] = needsReview;
		filters['Missing definitions'] = missing;
		filters['Stale evidence'] = (item) => item.status === 'stale';
		filters['Business rules'] = (item) => item.kind === 'rule';
		filters.Decided = (item) => !!item.decision;
	}
	const term = query.trim().toLowerCase();
	const visible = items
		.filter(filters[view])
		.filter((item) =>
			[nameOf(item), item.text, admin && item.original, admin && item.issue].some(
				(s) => s && s.toLowerCase().includes(term),
			),
		)
		.sort((a, b) => (admin ? order(a) - order(b) : 0) || byName(a, b));
	const current = visible.find((item) => item.target_id === selected) ?? visible[0];
	return (
		<>
			<div className="flex flex-wrap items-center gap-3">
				<div className="mr-auto text-secondary tabular-nums">
					{admin ? (
						<>
							{items.filter(needsReview).length} to review · {items.length} entries
						</>
					) : (
						<>{items.length} approved definitions</>
					)}
					{admin && <span> · {source.enabled ? 'Enabled' : 'Disabled'}</span>}
				</div>
				{admin && !dictionary.isError && (
					<Controls source={source} busy={busy || decision.isPending} refresh={refresh} />
				)}
			</div>
			{admin && busy && (
				<p role="status" className="rounded-lg bg-surface-default px-4 py-2">
					In progress · {source.state}
					{source.state === 'documentation' && (
						<>
							{' '}
							· {source.progress?.processed ?? 0} objects processed · Queries{' '}
							{source.query_state}
						</>
					)}
				</p>
			)}
			{admin && !busy && source.state !== 'ready' && (
				<p role="alert" className="text-error-text">
					Source state · {source.state}. Check the connection and setup status in
					Settings.
				</p>
			)}
			{admin && source.documentation_error && (
				<p role="alert">
					{source.documentation_error} Check model settings and refresh evidence.
				</p>
			)}
			{admin && source.last_documented && (
				<p className="text-secondary">
					Last complete dictionary · {new Date(source.last_documented).toLocaleString()}
				</p>
			)}
			{admin && run && (
				<details className="text-secondary">
					<summary className="cursor-pointer">
						Latest run · {run.status.replaceAll('_', ' ')}
					</summary>
					{run.usage && (
						<div className="mt-2 max-h-48 overflow-auto rounded-lg border border-divider bg-surface-default px-4">
							<Evidence data={run.usage} />
						</div>
					)}
				</details>
			)}
			{admin && run?.error && (
				<p role="alert" className="text-error-text">
					{run.status === 'stale'
						? 'Source changed. Refresh evidence to check the current definitions.'
						: run.error.replaceAll('_', ' ')}
				</p>
			)}
			{decision.isError && (
				<p role="alert" className="rounded-lg bg-error-bg px-4 py-2">
					{decision.error.message}
				</p>
			)}
			{decision.isSuccess && <p role="status">Decision saved.</p>}
			{decision.isPending && <p role="status">Checking and saving…</p>}
			{dictionary.isError ? (
				<p role="alert">
					{dictionary.error.message}{' '}
					<button type="button" className="text-link" onClick={refresh}>
						Retry
					</button>
				</p>
			) : !dictionary.data ? (
				<p role="status">Loading definitions…</p>
			) : !items.length ? (
				<div className="rounded-xl border border-divider bg-surface-default p-8 text-center">
					<h2 className="text-lg font-semibold">
						{admin
							? run?.status === 'stale'
								? 'Awaiting fresh evidence'
								: 'No documentation yet'
							: 'No approved definitions yet'}
					</h2>
					{admin && !busy && (
						<p className="mt-2 text-secondary">
							{source.enabled
								? 'Refresh evidence to generate a new set of definitions.'
								: 'Set up documentation to generate definitions for this database.'}
						</p>
					)}
				</div>
			) : (
				<div className="grid min-h-[22rem] flex-1 overflow-hidden rounded-xl border border-divider bg-surface-default md:grid-cols-[minmax(16rem,32%)_minmax(0,1fr)] max-md:min-h-[31rem] max-md:grid-rows-[minmax(12rem,35%)_minmax(17rem,1fr)]">
					<aside
						className="flex min-h-0 min-w-0 flex-col border-divider max-md:border-b md:border-r"
						aria-label="Dictionary entries"
					>
						<div className="space-y-2 border-b border-divider p-3">
							<input
								type="search"
								aria-label="Search documentation"
								className="block w-full rounded-lg border border-divider bg-surface-default px-3 py-2"
								placeholder="Search names or definitions"
								value={query}
								onChange={(event) => setQuery(event.target.value)}
							/>
							<select
								className="w-full rounded-lg bg-surface-system px-2 py-2 font-medium"
								value={view}
								onChange={(event) => setView(event.target.value)}
								aria-label="Filter entries"
							>
								{Object.entries(filters).map(([label, test]) => (
									<option key={label} value={label}>
										{label} ({items.filter(test).length})
									</option>
								))}
							</select>
						</div>
						<div className="min-h-0 overflow-y-auto">
							{visible.map((item) => (
								<button
									key={item.target_id}
									type="button"
									aria-pressed={item === current}
									onClick={() => setSelected(item.target_id)}
									className={
										'block w-full border-b border-l-4 border-b-divider p-3 text-left hover:bg-action-light-hover ' +
										(item === current
											? 'border-l-action bg-action-light-hover'
											: 'border-l-transparent')
									}
								>
									<span className="mb-1 flex flex-wrap items-center gap-2">
										<span className="text-xs uppercase tracking-wider text-secondary">
											{item.kind}
										</span>
										{admin && <Status item={item} />}
									</span>
									<span className="font-semibold [overflow-wrap:anywhere]">
										{nameOf(item)}
									</span>
									<span className="mt-1 line-clamp-2 text-xs leading-relaxed text-secondary [overflow-wrap:anywhere]">
										{item.text || (admin && item.original)}
									</span>
								</button>
							))}
						</div>
					</aside>
					{current ? (
						<Review
							key={JSON.stringify([current.target_id, current.version])}
							item={current}
							database={source.name}
							admin={admin}
							busy={source.state !== 'ready' || decision.isPending}
							submit={(payload) => {
								setSelected(payload.target_id);
								decision.mutate(payload);
							}}
						/>
					) : (
						<div className="p-8 text-center">
							<p>No entries match this search.</p>
							<button
								type="button"
								className="mt-3 text-link"
								onClick={() => {
									setQuery('');
									setView('All entries');
								}}
							>
								Clear filters
							</button>
						</div>
					)}
				</div>
			)}
			{!dictionary.isError && (
				<Concepts
					key={source.name}
					source={source}
					admin={admin}
					busy={busy || decision.isPending}
				/>
			)}
		</>
	);
};

const Documentation = ({ admin }: { admin: boolean }) => {
	const [database, setDatabase] = useState(
		() => new URLSearchParams(window.location.search).get('database') ?? '',
	);
	const sources = useQuery({
		queryKey: ['documentation', 'sources', admin],
		queryFn: documentationApi.sources,
		staleTime: 0,
		refetchInterval: (q) => (admin && q.state.data?.sources.some(running) ? 2500 : false),
	});
	const all = sources.isError ? [] : (sources.data?.sources ?? []);
	const source = all.find((s) => s.name === database) ?? all[0];
	const client = useQueryClient();
	return (
		<main className="h-full overflow-auto bg-surface-system p-4 text-sm text-body lg:p-7">
			<div className="mx-auto flex h-full min-h-[40rem] max-w-[1440px] flex-col gap-3">
				<header className="flex flex-wrap items-center gap-3">
					<h1 className="mr-auto text-2xl font-semibold">Data dictionary</h1>
					{source && (
						<label className="flex min-w-0 items-center gap-3 text-secondary">
							Database
							<select
								className="min-w-0 max-w-xs rounded-lg border border-divider bg-surface-default px-3 py-2 font-semibold text-body"
								value={source.name}
								onChange={(event) => setDatabase(event.target.value)}
							>
								{all.map((s) => (
									<option key={s.name} value={s.name}>
										{s.name}
									</option>
								))}
							</select>
						</label>
					)}
					<button
						type="button"
						className="font-medium text-link"
						disabled={sources.isFetching}
						onClick={() => client.invalidateQueries({ queryKey: ['documentation'] })}
					>
						Reload
					</button>
				</header>
				{sources.isError ? (
					<p role="alert">{sources.error.message}</p>
				) : !sources.data ? (
					<p role="status">Loading databases…</p>
				) : !source ? (
					<p>
						{admin
							? 'Connect a SQLite database to get started.'
							: 'No databases available.'}
					</p>
				) : (
					<Dictionary key={source.name} source={source} admin={admin} />
				)}
			</div>
		</main>
	);
};
export default Documentation;
