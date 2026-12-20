// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { conceptsApi } from '@/api/concepts';
import type { Concept, ConceptText, ConceptLink, ConceptDecision } from '@/types/concepts';
import type { DocumentationSource, DocumentationAction } from '@/types/documentation';
import { Evidence } from './Evidence';

const sourceLabel = (link: ConceptLink) =>
	[link.schema, link.table, link.column].filter(Boolean).join('.');

const status = (item: Concept) => {
	if (item.status === 'stale') return 'Stale';
	if (item.decision === 'reject') return 'Rejected';
	if (item.status === 'unresolved') return 'Unresolved';
	return item.proposed && !item.decision ? 'Pending' : 'Approved';
};

const control = 'rounded-md border border-divider bg-surface-system px-3 py-2 text-sm';
const action = control + ' font-medium hover:bg-surface-notification disabled:opacity-50';

const Summary = ({ entry, select }: { entry: ConceptText; select?: (id: string) => void }) => (
	<div className="space-y-2 text-sm [overflow-wrap:anywhere]">
		<h4 className="text-base font-medium">{entry.name}</h4>
		<p>{entry.definition || 'Definition needed'}</p>
		<p className="text-secondary">
			{entry.grain} · Unit {entry.unit}
		</p>
		<ul className="space-y-1.5">
			{entry.links.map((link, i) => (
				<li key={i}>
					<span className="capitalize text-secondary">
						{link.role.replaceAll('_', ' ')}{' '}
					</span>
					{link.via && <span>via {link.via} → </span>}
					{link.focus ? (
						<a
							href={'/data?focus=' + encodeURIComponent(link.focus)}
							className="underline"
						>
							{sourceLabel(link)}
						</a>
					) : (
						sourceLabel(link)
					)}
					{link.concept_id && select && (
						<button
							type="button"
							className="ml-2 font-medium underline"
							onClick={() => select(link.concept_id!)}
						>
							View concept
						</button>
					)}
				</li>
			))}
		</ul>
	</div>
);

const Editor = ({
	item,
	draft,
	save,
	busy,
}: {
	item: Concept;
	draft: ConceptText;
	save: (
		values: Pick<
			ConceptDecision,
			'action' | 'reason' | 'name' | 'definition' | 'keep_links' | 'restore_version'
		>,
	) => void;
	busy: boolean;
}) => {
	const [mode, setMode] = useState<DocumentationAction>();
	const [revision, setRevision] = useState<string>();
	const [reason, setReason] = useState('');
	const [name, setName] = useState(draft.name);
	const [definition, setDefinition] = useState(draft.definition);
	const [links, setLinks] = useState(draft.links.map(() => true));
	const changed = name !== draft.name || definition !== draft.definition || links.includes(false);
	const valid =
		name.trim() &&
		definition.trim() &&
		changed &&
		(item.status !== 'unresolved' || definition !== draft.definition);
	return (
		<fieldset disabled={busy} className="min-w-0 space-y-3 disabled:opacity-60">
			<details>
				<summary className="cursor-pointer font-medium">Evidence and uncertainty</summary>
				<Evidence data={item.evidence ?? {}} />
			</details>
			<details>
				<summary className="cursor-pointer font-medium">Revision history</summary>
				{item.history?.map((h) => (
					<div key={h.version} className="space-y-2 border-b border-divider py-3">
						<p className="text-secondary">
							{h.action} · {new Date(h.at).toLocaleString()} {h.actor}
						</p>
						{h.content && <Summary entry={h.content} />}
						{h.reason && <p>{h.reason}</p>}
						{h.restorable && h.version !== item.published_version && (
							<button
								className={action}
								onClick={() => {
									setMode('restore');
									setRevision(h.version);
								}}
							>
								Restore this revision
							</button>
						)}
					</div>
				))}
			</details>
			{mode ? (
				<form
					className="space-y-3"
					onSubmit={(event) => {
						event.preventDefault();
						if (busy || (mode === 'edit' && !valid)) return;
						save({
							action: mode,
							reason,
							...(mode === 'edit'
								? {
										name,
										definition,
										keep_links: links.flatMap((yes, i) => (yes ? [i] : [])),
									}
								: mode === 'restore'
									? { restore_version: revision }
									: {}),
						});
					}}
				>
					{mode === 'edit' && (
						<>
							<label className="block">
								Concept name
								<input
									required
									className={control + ' block w-full'}
									maxLength={512}
									value={name}
									onChange={(e) => setName(e.target.value)}
								/>
							</label>
							<label className="block">
								Business definition
								<textarea
									className={control + ' block w-full'}
									required
									rows={3}
									maxLength={2000}
									value={definition}
									onChange={(e) => setDefinition(e.target.value)}
								/>
							</label>
							{item.status === 'unresolved' && (
								<p>Resolve the uncertainty in your own wording before approving.</p>
							)}
							{draft.links.map((link, i) => (
								<label key={i} className="flex items-center gap-2">
									<input
										type="checkbox"
										checked={links[i]}
										disabled={i === 0}
										onChange={() =>
											setLinks(links.map((v, j) => (i === j ? !v : v)))
										}
									/>
									<span className={links[i] ? '' : 'line-through'}>
										{link.role.replaceAll('_', ' ')} {sourceLabel(link)}
									</span>
								</label>
							))}
						</>
					)}
					{mode === 'reject' && <p>Reject the draft and keep any prior approval?</p>}
					{mode === 'restore' && <p>Restore the selected approved revision?</p>}
					<label className="block">
						Private review note
						<input
							className={control + ' block w-full'}
							maxLength={500}
							value={reason}
							onChange={(e) => setReason(e.target.value)}
						/>
					</label>
					<button type="submit" className={action} disabled={mode === 'edit' && !valid}>
						{
							{
								approve: 'Confirm approval',
								edit: 'Approve changes',
								reject: 'Confirm rejection',
								restore: 'Confirm restore',
							}[mode]
						}
					</button>
					<button
						type="button"
						className="ml-3 underline"
						onClick={() => setMode(undefined)}
					>
						Cancel
					</button>
				</form>
			) : (
				<div className="flex flex-wrap gap-2">
					{!item.decision && item.status === 'reviewed' && (
						<button className={action} onClick={() => setMode('approve')}>
							Approve concept
						</button>
					)}
					<button className={action} onClick={() => setMode('edit')}>
						Edit concept
					</button>
					{!item.decision && (
						<button className={action} onClick={() => setMode('reject')}>
							Reject concept
						</button>
					)}
				</div>
			)}
		</fieldset>
	);
};

export const Concepts = ({
	source,
	admin,
	busy,
}: {
	source: DocumentationSource;
	admin: boolean;
	busy: boolean;
}) => {
	const [open, setOpen] = useState(false);
	const [query, setQuery] = useState('');
	const [filter, setFilter] = useState('All');
	const [selected, select] = useState('');
	const client = useQueryClient();
	const list = useQuery({
		queryKey: ['documentation', 'concepts', source.name, admin, source.state],
		queryFn: () => conceptsApi.list(source.name),
		enabled: open,
		staleTime: 0,
	});
	const mutation = useMutation({
		mutationFn: conceptsApi.decide,
		onSettled: () => client.invalidateQueries({ queryKey: ['documentation'] }),
	});
	const rows = (list.data ?? []).filter((item) => {
		if (filter !== 'All' && status(item) !== filter) return false;
		return (
			[item.proposed, item.published].some(
				(content) =>
					content &&
					[content.name, content.definition, ...content.links.map(sourceLabel)]
						.join(' ')
						.toLowerCase()
						.includes(query.trim().toLowerCase()),
			) ||
			(!query && item.status === 'stale')
		);
	});
	const current = rows.find((item) => item.id === selected) ?? rows[0];
	const go = (id: string) => {
		setFilter('All');
		setQuery('');
		select(id);
	};
	return (
		<details
			className="rounded-xl border border-divider p-4"
			onToggle={(event) => setOpen(event.currentTarget.open)}
		>
			<summary className="cursor-pointer text-base font-semibold">Concepts</summary>
			{open && (
				<div className="mt-3 space-y-3">
					<p className="text-sm text-secondary">
						Business definitions across tables and views. Decisions here leave field
						descriptions and joins unchanged.
					</p>
					<div className="flex flex-wrap gap-2">
						<input
							type="search"
							aria-label="Search concepts"
							placeholder="Search concepts and fields"
							className={control + ' grow'}
							value={query}
							onChange={(e) => setQuery(e.target.value)}
						/>
						{admin && (
							<select
								aria-label="Concept status"
								className={control}
								value={filter}
								onChange={(e) => setFilter(e.target.value)}
							>
								{[
									'All',
									'Pending',
									'Approved',
									'Rejected',
									'Unresolved',
									'Stale',
								].map((s) => (
									<option key={s}>{s}</option>
								))}
							</select>
						)}
					</div>
					{list.isError ? (
						<p role="alert">{list.error.message}</p>
					) : list.isPending ? (
						<p>Loading concepts…</p>
					) : !current ? (
						<p>No matching concepts.</p>
					) : (
						<div className="grid gap-4 md:grid-cols-[minmax(10rem,1fr)_2fr]">
							<div className="max-h-96 space-y-1 overflow-y-auto">
								{rows.map((item) => (
									<button
										type="button"
										key={item.id}
										aria-pressed={item === current}
										className="block w-full rounded-md p-2 text-left text-sm hover:bg-surface-notification aria-pressed:bg-surface-notification [overflow-wrap:anywhere]"
										onClick={() => select(item.id)}
									>
										<span>
											{(item.proposed ?? item.published)?.name ??
												'Refresh evidence'}
										</span>
										<span className="block text-xs text-secondary">
											{status(item)}
										</span>
									</button>
								))}
							</div>
							<div className="min-w-0 space-y-4 text-sm">
								{current.published && (
									<section className="space-y-1 rounded-lg border border-divider p-3">
										<h3 className="text-secondary">Published</h3>
										<Summary entry={current.published} select={go} />
									</section>
								)}
								{current.status === 'stale' && (
									<p>Refresh documentation before reviewing this concept.</p>
								)}
								{admin && current.proposed && (
									<>
										{(!current.decision || current.decision === 'reject') && (
											<section className="space-y-1 p-3">
												<h3 className="text-secondary">
													{current.decision
														? 'Rejected draft'
														: 'Proposed'}
												</h3>
												<Summary entry={current.proposed} select={go} />
											</section>
										)}
										<Editor
											key={current.version}
											item={current}
											draft={current.proposed}
											busy={busy || mutation.isPending}
											save={(values) =>
												mutation.mutate({
													...values,
													database_name: source.name,
													id: current.id,
													version: current.version!,
													published_version: current.published_version!,
												})
											}
										/>
										{mutation.isError && (
											<p role="alert">{mutation.error.message}</p>
										)}
									</>
								)}
							</div>
						</div>
					)}
				</div>
			)}
		</details>
	);
};

export const ConceptLinks = ({ databaseName, table }: { databaseName: string; table: string }) => {
	const { data, isError } = useQuery({
		queryKey: ['documentation', 'concepts', databaseName, 'catalog'],
		queryFn: () => conceptsApi.list(databaseName),
		retry: false,
		staleTime: 0,
	});
	const entries = data?.flatMap((item) =>
		item.published?.links.some((link) => link.table === table) ? [item.published] : [],
	);
	if (isError || !entries?.length) return null;
	return (
		<section className="space-y-2 rounded-xl border border-divider p-4">
			<h3 className="font-medium">Approved concepts</h3>
			{entries.map((entry) => (
				<details key={entry.links[0].focus}>
					<summary className="cursor-pointer underline">{entry.name}</summary>
					<Summary entry={entry} />
				</details>
			))}
		</section>
	);
};
