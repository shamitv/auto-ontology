// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import type {
	DocumentationAction,
	DocumentationDecision,
	DocumentationItem,
} from '@/types/documentation';
import { Evidence } from './Evidence';

const past: Record<DocumentationAction, string> = {
	approve: 'Approved',
	edit: 'Edited',
	reject: 'Rejected',
	restore: 'Restored',
};

const states: Record<DocumentationItem['status'], string> = {
	stale: 'Stale evidence',
	unresolved: 'Unresolved',
	withheld: 'Withheld',
	reviewed: 'Pending review',
	ambiguous: 'Ambiguous',
	contradicted: 'Contradicted',
	insufficient: 'Insufficient evidence',
	snapshot_consistent: 'Snapshot match',
};

export const nameOf = (item: DocumentationItem) =>
	item.kind === 'rule' && item.column?.startsWith(item.table + '.')
		? item.column
		: [item.table, item.column].filter(Boolean).join('.');
export const needsReview = (item: DocumentationItem) =>
	!item.decision || item.decision === 'restore' || item.status === 'stale';
export const missing = (item: DocumentationItem) =>
	item.kind !== 'rule' && !item.original?.trim() && !item.text?.trim();

export const Status = ({ item }: { item: DocumentationItem }) => {
	const stale = item.status === 'stale';
	const pending = needsReview(item);
	const label = stale
		? states.stale
		: item.decision
			? past[item.decision]
			: missing(item)
				? 'Missing'
				: states[item.status];
	const color = !pending
		? 'bg-surface-notification'
		: stale || item.status === 'contradicted'
			? 'bg-error-bg'
			: 'bg-warning-bg';
	return <span className={'rounded px-1.5 py-0.5 text-xs font-medium ' + color}>{label}</span>;
};

const DecisionForm = ({
	item,
	database,
	submit,
	busy,
}: {
	item: DocumentationItem;
	database: string;
	submit: (payload: DocumentationDecision) => void;
	busy: boolean;
}) => {
	const [action, setAction] = useState<DocumentationAction | null>(null);
	const [text, setText] = useState(item.text || item.original || '');
	const [reason, setReason] = useState('');
	const rule = item.kind === 'rule';
	const actions: Record<DocumentationAction, string> = {
		approve: rule ? 'Acknowledge rule' : 'Approve',
		reject: rule ? 'Reject rule' : 'Reject',
		edit: 'Edit',
		restore: 'Restore previous definition',
	};
	const allowed: DocumentationAction[] = [];
	if (item.status === 'stale')
		return (
			<p className="rounded-lg bg-warning-bg px-4 py-3">
				Refresh evidence for this database before deciding.
			</p>
		);
	if (item.decision === 'approve' || item.decision === 'edit') {
		if (!rule && !item.protected) allowed.push('restore');
	} else if (!item.decision || item.decision === 'restore') {
		if (!item.protected) {
			if (
				rule
					? item.status === 'snapshot_consistent'
					: item.status === 'reviewed' && item.text?.trim()
			)
				allowed.push('approve');
			if (!rule) allowed.push('edit');
		}
		allowed.push('reject');
	}
	if (!allowed.length) return null;
	const confirmation: Record<DocumentationAction, string> = {
		approve: rule
			? 'Acknowledge this observation for the documentation?'
			: 'Use the proposed definition for this entry?',
		edit: 'Save your definition for this entry?',
		reject: rule
			? 'Reject this rule candidate?'
			: 'Reject this proposal and keep the current definition?',
		restore: 'Return to the definition from before your decision?',
	};
	const submitLabel: Record<DocumentationAction, string> = {
		approve: rule ? 'Confirm acknowledgment' : 'Confirm approval',
		edit: 'Save definition',
		reject: 'Confirm rejection',
		restore: 'Confirm restore',
	};
	return (
		<fieldset disabled={busy} className="min-w-0 disabled:opacity-60">
			<legend className="sr-only">Review {nameOf(item)}</legend>
			{action && allowed.includes(action) ? (
				<form
					className="space-y-3 rounded-xl border border-divider bg-surface-system p-4"
					onSubmit={(event) => {
						event.preventDefault();
						if (busy || (action === 'edit' && !text.trim())) return;
						submit({
							database_name: database,
							target_id: item.target_id,
							version: item.version,
							action,
							...(action === 'edit' ? { text: text.trim() } : {}),
							...(reason.trim() ? { reason: reason.trim() } : {}),
						});
						setAction(null);
					}}
				>
					<p className="font-semibold">{confirmation[action]}</p>
					{action === 'edit' && (
						<label className="block">
							Definition
							<textarea
								className="mt-1 block w-full rounded-lg border border-divider bg-surface-default p-3"
								rows={5}
								maxLength={2000}
								required
								value={text}
								onChange={(event) => setText(event.target.value)}
							/>
						</label>
					)}
					<label className="block">
						Reason (optional)
						<input
							className="mt-1 block w-full rounded-lg border border-divider bg-surface-default px-3 py-2"
							maxLength={500}
							value={reason}
							onChange={(event) => setReason(event.target.value)}
						/>
					</label>
					<div className="flex flex-wrap items-center gap-4">
						<button
							type="submit"
							className="rounded-lg bg-action-button px-4 py-2 font-semibold text-on-button hover:bg-action-button-hover disabled:opacity-50"
							disabled={action === 'edit' && !text.trim()}
						>
							{submitLabel[action]}
						</button>
						<button
							type="button"
							className="text-link"
							onClick={() => {
								setAction(null);
								setReason('');
								setText(item.text || item.original || '');
							}}
						>
							Cancel
						</button>
					</div>
				</form>
			) : (
				<div className="flex flex-wrap gap-2">
					{allowed.map((choice) => (
						<button
							key={choice}
							type="button"
							className={
								choice === 'approve'
									? 'rounded-lg bg-action-button px-4 py-2 font-semibold text-on-button hover:bg-action-button-hover'
									: 'rounded-lg border border-divider px-4 py-2 font-semibold hover:bg-surface-system'
							}
							onClick={() => setAction(choice)}
						>
							{actions[choice]}
						</button>
					))}
				</div>
			)}
		</fieldset>
	);
};

export const Review = ({
	admin,
	item,
	database,
	submit,
	busy,
}: {
	admin: boolean;
	item: DocumentationItem;
	database: string;
	submit: (payload: DocumentationDecision) => void;
	busy: boolean;
}) => {
	const rule = item.kind === 'rule';
	const evidence = item.evidence && Object.keys(item.evidence).length > 0;
	return (
		<article
			className="min-w-0 space-y-5 overflow-y-auto p-5 text-sm leading-relaxed [overflow-wrap:anywhere] lg:p-7"
			aria-label="Entry details"
		>
			<header>
				<div className="mb-2 flex flex-wrap items-center gap-2">
					<span className="text-xs font-semibold uppercase tracking-wider text-secondary">
						{item.kind}
					</span>
					{admin && <Status item={item} />}
				</div>
				<h2 className="text-xl font-semibold">{nameOf(item)}</h2>
			</header>
			{admin ? (
				<>
					{rule ? (
						<div className="space-y-2">
							<p className="font-medium">{item.text || item.original}</p>
							<p className="text-secondary">
								{states[item.status]} · Reviewing a rule records a documentation
								decision only. It does not publish a metric or change queries.
							</p>
						</div>
					) : (
						<div className="grid gap-3 lg:grid-cols-2">
							<section className="rounded-xl border border-divider p-4">
								<h3 className="mb-2 font-semibold text-secondary">
									Original definition
								</h3>
								<p className="whitespace-pre-wrap">
									{item.original || 'No definition recorded.'}
								</p>
							</section>
							<section className="rounded-xl border border-divider bg-action-light-hover p-4">
								<h3 className="mb-2 font-semibold">
									{item.decision === 'edit' ? 'Edited' : 'Proposed'} definition
								</h3>
								<p className="whitespace-pre-wrap">
									{item.text || 'No proposal available.'}
								</p>
								{item.basis && (
									<p className="mt-3 text-xs capitalize text-secondary">
										{item.basis.replaceAll('_', ' ')}
									</p>
								)}
							</section>
						</div>
					)}
					{item.issue && (
						<p className="rounded-lg bg-warning-bg px-4 py-3">{item.issue}</p>
					)}
					{item.protected && (
						<p className="text-secondary">
							This definition is protected from replacement.
						</p>
					)}
					<DecisionForm item={item} database={database} submit={submit} busy={busy} />
				</>
			) : (
				<p className="whitespace-pre-wrap">{item.text}</p>
			)}
			{evidence && (
				<details className="border-t border-divider pt-4" open={rule}>
					<summary className="cursor-pointer font-semibold">
						{rule ? 'Rule checks' : 'Supporting evidence'}
					</summary>
					<div className="mt-2">
						{item.observed_at && (
							<p className="text-xs text-secondary">
								Checked {new Date(item.observed_at).toLocaleString()}
							</p>
						)}
						<Evidence data={item.evidence} />
					</div>
				</details>
			)}
			{admin && !!item.history?.length && (
				<section className="border-t border-divider pt-4">
					<h3 className="font-semibold">Decision history</h3>
					<ol className="mt-3 space-y-3">
						{item.history.map((event, i) => (
							<li key={i} className="border-l-2 border-divider pl-3">
								<p className="font-medium">
									{past[event.action]}
									{event.actor && ' by ' + event.actor}
								</p>
								{event.at && (
									<time className="text-xs text-secondary" dateTime={event.at}>
										{new Date(event.at).toLocaleString()}
									</time>
								)}
								{event.reason && <p>{event.reason}</p>}
								{event.text && (
									<p className="mt-1 whitespace-pre-wrap text-secondary">
										{event.text}
									</p>
								)}
							</li>
						))}
					</ol>
				</section>
			)}
		</article>
	);
};
