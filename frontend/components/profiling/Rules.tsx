// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { profilingApi } from '@/api/profiling';
import type { Evidence, Hypothesis, ReviewReceipt, TableProfile } from '@/types/profiling';
import { Loading, Notice, Panel, Status, Values, cardClass, fieldClass } from './Elements';
import { Findings, Inputs } from './Findings';
import { ReviewForm } from './ReviewForm';
import { formula, label, reviewable, time } from './presentation';

const limits: Record<string, string> = {
	reporting_basis_required:
		'Several reporting dates fit these records. Choose the reporting basis before using a monthly result.',
	line_allocation_not_identifiable:
		'A basket total can be verified. More than one line allocation fits that total.',
};

const RuleStatus = ({ rule }: { rule: Hypothesis }) => (
	<span className="flex flex-wrap gap-1.5">
		<Status value={rule.verdict} />
		{!rule.current && <Status value="outdated" />}
		{rule.review_action && <Status value={rule.review_action} />}
		{rule.publication_status && <Status value={rule.publication_status} />}
	</span>
);

const ruleFields = {
	period_start: 'Period start',
	population: 'Population',
	eligible: 'Eligible controls',
	excluded: 'Excluded',
	targets: 'Target records',
	informative: 'Distinguishing cases',
	agreement_controls: 'Agreement controls',
	violations: 'Violations',
	missing_left: 'Missing left',
	missing_right: 'Missing right',
	signed_error: 'Signed error',
	absolute_error: 'Absolute error',
	outside: 'Outside scope',
	outside_violations: 'Outside violations',
	shifted_periods: 'Shifted periods',
	shifted_amount: 'Shifted amount',
	two_solutions: 'Multiple allocations',
	impossible: 'Impossible allocations',
	basket: 'Basket total',
};

const RuleEvidence = ({
	rule,
	select,
	canReview,
}: {
	rule: Evidence;
	select: (id: string) => void;
	canReview: boolean;
}) => (
	<>
		<header className="space-y-2">
			<h3 className="text-base font-semibold text-heading [overflow-wrap:anywhere] dark:text-zinc-100">
				{formula(rule)}
			</h3>
			<RuleStatus rule={rule} />
			<p className="text-xs text-secondary [overflow-wrap:anywhere] dark:text-zinc-400">
				{[
					label(rule.origin),
					rule.formula.unit,
					rule.formula.sequence && 'Ordered by ' + rule.formula.sequence,
					time(rule.snapshot_at),
					'Version ' + rule.version.slice(0, 12),
				]
					.filter(Boolean)
					.join(' · ')}
			</p>
			<p className="break-words text-xs">{rule.tables.map((t) => t.name).join(' · ')}</p>
		</header>
		{rule.limitation && <Notice>{limits[rule.limitation] ?? label(rule.limitation)}</Notice>}
		{rule.evidence.withheld || !Object.keys(rule.evidence).length ? (
			<Notice>Detailed evidence is unavailable.</Notice>
		) : (
			<>
				<Values data={rule.evidence} fields={ruleFields} />
				<Inputs data={rule.evidence} />
			</>
		)}
		{!!rule.alternatives.length && (
			<div>
				<h4 className="mb-2 font-medium">Competing interpretations</h4>
				{rule.alternatives.map((a) => (
					<button
						type="button"
						key={a.id}
						className="flex w-full cursor-pointer flex-wrap items-center justify-between gap-2 border-t border-zinc-200 py-2 text-left hover:underline dark:border-zinc-700"
						onClick={() => select(a.id)}
					>
						{formula(a)} <Status value={a.verdict} />
					</button>
				))}
			</div>
		)}
		{canReview && !!rule.reviews.length && (
			<div>
				<h4 className="font-medium">Decisions</h4>
				{rule.reviews.map((r, i) => (
					<div key={i} className="mt-2 space-y-1">
						<div className="flex flex-wrap items-center gap-2 text-xs">
							<Status value={r.action} />
							{r.reviewer && r.reviewer + ' · '}
							{time(r.reviewed_at)}
						</div>
						{r.rationale && (
							<p className="whitespace-pre-wrap break-words">{r.rationale}</p>
						)}
					</div>
				))}
			</div>
		)}
		{canReview &&
			rule.definitions.map((d) => (
				<details
					key={d.publication_id ?? d.id}
					className="space-y-2 rounded-lg border border-zinc-200 p-3 dark:border-zinc-700"
				>
					<summary className="cursor-pointer break-words">
						{d.question} · {d.status ? label(d.status) : 'Unpublished'}
					</summary>
					<Values
						data={d}
						fields={{
							id: 'Definition',
							definition_hash: 'Definition hash',
							publication_id: 'Publication',
						}}
					/>
					{!!d.aliases.length && <p>Aliases · {d.aliases.join(' · ')}</p>}
				</details>
			))}
	</>
);

const EvidencePanel = ({
	ruleId,
	review,
	canReview,
	queryKey,
	select,
	onSaved,
}: {
	ruleId: string;
	review: boolean;
	canReview: boolean;
	queryKey: string[];
	select: (id: string) => void;
	onSaved: (receipt: ReviewReceipt) => void;
}) => {
	const client = useQueryClient();
	const rule = useQuery({
		queryKey: [...queryKey, 'evidence', ruleId],
		queryFn: () => profilingApi.evidence(ruleId),
		gcTime: 0,
		retry: false,
	});
	if (rule.isError)
		return (
			<Notice retry={rule.refetch}>
				Unable to read this evidence. Check the current scope and permissions.
			</Notice>
		);
	if (!rule.data) return <Loading />;
	const reload = () => {
		void client.invalidateQueries({ queryKey });
	};
	return (
		<article className={cardClass}>
			<RuleEvidence rule={rule.data} select={select} canReview={canReview} />
			{review && canReview && reviewable(rule.data) && !rule.data.evidence.withheld && (
				<ReviewForm
					key={rule.data.version}
					rule={rule.data}
					reload={reload}
					onSaved={(r) => {
						onSaved(r);
						reload();
					}}
				/>
			)}
		</article>
	);
};

export const Rules = ({
	data,
	review,
	canReview,
	owner,
}: {
	data: TableProfile;
	review: boolean;
	canReview: boolean;
	owner: string;
}) => {
	const [current, setCurrent] = useState('');
	const [filter, setFilter] = useState(review ? 'pending' : 'all');
	const [receipt, setReceipt] = useState<ReviewReceipt | null>(null);
	const id = data.profile!.run_id;
	const queryKey = ['profiling', owner, data.table_id, 'rules', id];
	const rules = useQuery({
		queryKey,
		queryFn: () => profilingApi.hypotheses(data.table_id, id),
		gcTime: 0,
		retry: false,
	});
	if (rules.isError)
		return <Notice retry={rules.refetch}>Unable to load interpretations.</Notice>;
	if (!rules.data) return <Loading />;
	const rows = rules.data.filter(
		(r) => filter === 'all' || (filter === 'pending' ? reviewable(r) : !!r.review_action),
	);
	const selected = rows.find((r) => r.id === current) ?? rows[0];
	const otherChecks = data.findings.filter((f) =>
		['experiment', 'reconcile', 'allocation'].includes(f.kind),
	);
	return (
		<>
			{receipt && (
				<Notice>
					{receipt.definition_id
						? 'Definition approved. It still requires separate publication.'
						: 'Decision recorded.'}{' '}
					Review ID · {receipt.id}
				</Notice>
			)}
			<Panel
				title={review ? 'Review Queue' : 'Business Rules'}
				hint={
					review
						? canReview
							? 'Inspect the current evidence before recording a version-specific decision.'
							: 'You can inspect permitted evidence and recorded decisions.'
						: 'Compare alternative formulas against independent observations. The review queue records decisions for each version.'
				}
			>
				{rules.data.length > 0 && (
					<label className="flex items-center gap-2 text-sm">
						Show
						<select
							className={fieldClass}
							value={filter}
							onChange={(e) => {
								setCurrent('');
								setFilter(e.target.value);
							}}
						>
							<option value="all">All interpretations</option>
							<option value="pending">Awaiting review</option>
							<option value="decided">Decisions recorded</option>
						</select>
					</label>
				)}
				{selected ? (
					<div className="@container">
						<div className="grid items-start gap-4 @3xl:grid-cols-[minmax(14rem,1fr)_minmax(0,2fr)]">
							<div className="grid max-h-80 min-w-0 gap-2 overflow-y-auto p-0.5 @3xl:max-h-[70vh]">
								{rows.map((r) => (
									<button
										key={r.id}
										type="button"
										aria-pressed={r.id === selected.id}
										onClick={() => setCurrent(r.id)}
										className="min-w-0 cursor-pointer space-y-2 rounded-lg border border-zinc-200 p-3 text-left hover:border-[#76b900] aria-pressed:border-[#76b900] aria-pressed:bg-[#76b900]/5 dark:border-zinc-700 dark:aria-pressed:border-[#76b900]"
									>
										<span className="block text-sm font-medium [overflow-wrap:anywhere]">
											{formula(r)}
										</span>
										<span className="block text-xs text-secondary dark:text-zinc-400">
											{time(r.snapshot_at)}
										</span>
										<RuleStatus rule={r} />
									</button>
								))}
							</div>
							<EvidencePanel
								key={selected.id}
								queryKey={queryKey}
								ruleId={selected.id}
								review={review}
								canReview={canReview}
								select={(id) => {
									setFilter('all');
									setCurrent(id);
								}}
								onSaved={(r) => {
									setReceipt(r);
									setFilter('all');
									setCurrent(selected.id);
								}}
							/>
						</div>
					</div>
				) : (
					<Notice>
						{rules.data.length
							? 'No interpretations match this filter.'
							: 'No interpretations are available for this snapshot.'}
					</Notice>
				)}
			</Panel>
			{!review && !!otherChecks.length && (
				<Panel title="Comparison results">
					<Findings items={otherChecks} empty="No comparisons." />
				</Panel>
			)}
		</>
	);
};
