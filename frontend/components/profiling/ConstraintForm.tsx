// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { profilingApi } from '@/api/profiling';
import { Button } from '@/common/Button';
import { ConfirmModal } from '@/common/modal';
import { ButtonTheme } from '@/enums/button';
import type {
	ConstraintCandidate,
	ConstraintDraft,
	ConstraintReview,
	SqlConstraint,
} from '@/types/profiling';
import { fieldClass, Notice } from './Elements';
import { label } from './presentation';

const policies = {
	preaggregate: 'Aggregate child rows by all keys before joining',
	prohibit: 'Prohibit this join',
	allow: 'Allow a direct one-to-one join',
};
const populations = {
	all_parents: 'All parents, including unmatched rows',
	matched: 'Only parents with matching rows',
};
const decisions = {
	approve: 'Approve constraint',
	reject: 'Reject constraint',
	request_evidence: 'Request evidence',
};

export const ConstraintRule = ({
	rule,
	canReview,
}: {
	rule: SqlConstraint;
	canReview: boolean;
}) => (
	<div className="space-y-1 text-sm [overflow-wrap:anywhere]">
		<p>
			<strong>Measure</strong> · {rule.parent_schema}.{rule.parent_table}.{rule.measure} ·{' '}
			{rule.aggregations.join(', ').toUpperCase()} · {rule.unit}
		</p>
		<p>
			<strong>Grain</strong> · One parent per (
			{[...rule.parent_keys, rule.start_column].filter(Boolean).join(', ')}) ·{' '}
			{populations[rule.population]}
		</p>
		<p>
			<strong>{label(rule.cardinality)}</strong> · {policies[rule.join_policy]} ·{' '}
			{rule.child_schema}.{rule.child_table} ({rule.child_keys.join(', ')})
		</p>
		{rule.event_column && (
			<p>
				Event time · {rule.start_column} ≤ {rule.event_column} &lt; {rule.end_column}. A
				null end date keeps the interval open.
			</p>
		)}
		{rule.unit_column && (
			<p>
				Unit filter · {rule.unit_column} = {rule.unit}
			</p>
		)}
		{rule.issuer_column && (
			<p>
				Issuer filter · {rule.issuer_column}
				{canReview && rule.issuer_value && ' = ' + rule.issuer_value}
			</p>
		)}
		{rule.date_column && (
			<p>
				Effective period · {rule.date_column}
				{rule.valid_from && ' from ' + rule.valid_from + ' (inclusive)'}
				{rule.valid_until && ' until ' + rule.valid_until + ' (exclusive)'}
			</p>
		)}
	</div>
);

type FormProps = {
	candidate: ConstraintCandidate;
	reload: () => void;
};

export const ConstraintForm = (props: FormProps) => {
	const [open, setOpen] = useState(false);
	return (
		<div className="space-y-3 border-t border-zinc-200 pt-3 dark:border-zinc-700">
			<Button
				theme={ButtonTheme.Secondary}
				aria-expanded={open}
				onClick={() => setOpen(!open)}
			>
				{open ? 'Close constraint review' : 'Review a SQL constraint'}
			</Button>
			{open && <Editor {...props} />}
		</div>
	);
};

const Editor = ({ candidate, reload }: FormProps) => {
	const unitColumns = candidate.columns.filter((c) =>
		['currency', 'currency_code', 'unit', 'unit_code', 'unit_of_measure', 'uom'].includes(
			c.name.toLowerCase(),
		),
	);
	const [draft, setDraft] = useState<ConstraintDraft>({
		comparison_id: candidate.comparison_id,
		measure_id: '',
		term_id: '',
		unit: '',
		aggregations: [],
		join_policy: 'preaggregate',
		population: 'all_parents',
		unit_column_id: unitColumns.length === 1 ? unitColumns[0].id : null,
		issuer_column_id: null,
		issuer_value: null,
		date_column_id: null,
		valid_from: null,
		valid_until: null,
	});
	const [action, setAction] = useState<ConstraintReview['action'] | ''>('');
	const [reason, setReason] = useState('');
	const [decision, setDecision] = useState<ConstraintReview | null>(null);
	const preview = useMutation({
		mutationFn: profilingApi.previewConstraint,
		gcTime: 0,
		retry: false,
		onError: reload,
	});
	const review = useMutation({
		mutationFn: profilingApi.reviewConstraint,
		gcTime: 0,
		retry: false,
		onSuccess: () => {
			setAction('');
			setReason('');
		},
		onSettled: () => {
			setDecision(null);
			preview.reset();
			return reload();
		},
	});
	const measures = candidate.measures.filter((m) => m.terms.length);
	const terms = measures.find((m) => m.id === draft.measure_id)?.terms ?? [];
	const update = (patch: Partial<ConstraintDraft>) => setDraft({ ...draft, ...patch });
	const column = (name: string, id: string | null, change: (id: string | null) => void) => (
		<label className="grid gap-1">
			{name}
			<select
				className={fieldClass}
				value={id ?? ''}
				onChange={(e) => change(e.target.value || null)}
			>
				<option value="">None</option>
				{candidate.columns.map((c) => (
					<option key={c.id} value={c.id}>
						{c.name}
					</option>
				))}
			</select>
		</label>
	);
	if (review.isSuccess)
		return (
			<Notice>
				{label(review.data.status)} · Version {review.data.version.slice(0, 12)}. See SQL
				constraints for the latest publication status.{' '}
				<Button theme={ButtonTheme.Secondary} onClick={() => review.reset()}>
					Review another version
				</Button>
			</Notice>
		);
	if (!candidate.measures.length)
		return <Notice>No eligible numeric parent measures are available.</Notice>;
	if (!measures.length)
		return <Notice>Map a glossary term to the parent table before review.</Notice>;
	const validPeriod =
		!draft.date_column_id ||
		((draft.valid_from || draft.valid_until) &&
			(!draft.valid_from || !draft.valid_until || draft.valid_from < draft.valid_until));
	const selectedColumns = [
		draft.measure_id,
		draft.unit_column_id,
		draft.issuer_column_id,
		draft.date_column_id,
	].filter(Boolean);
	const distinct = new Set(selectedColumns).size === selectedColumns.length;
	return (
		<>
			<p className="text-xs [overflow-wrap:anywhere]">
				Parent · {candidate.parent.name} ({candidate.parent_keys.join(', ')}) → Child ·{' '}
				{candidate.child.name} ({candidate.child_keys.join(', ')}) ·{' '}
				{label(candidate.cardinality)}
			</p>
			<fieldset
				disabled={preview.isPending || preview.isSuccess}
				className="grid min-w-0 gap-3 sm:grid-cols-2 lg:grid-cols-3"
			>
				<label className="grid gap-1">
					Parent measure
					<select
						className={fieldClass}
						value={draft.measure_id}
						onChange={(e) => update({ measure_id: e.target.value, term_id: '' })}
					>
						<option value="">Select a measure</option>
						{measures.map((m) => (
							<option key={m.id} value={m.id}>
								{m.name}
							</option>
						))}
					</select>
				</label>
				<label className="grid gap-1">
					Linked term
					<select
						className={fieldClass}
						disabled={!terms.length}
						value={draft.term_id}
						onChange={(e) => update({ term_id: e.target.value })}
					>
						<option value="">Select a term</option>
						{terms.map((t) => (
							<option key={t.id} value={t.id}>
								{t.name}
							</option>
						))}
					</select>
				</label>
				<label className="grid gap-1">
					Unit
					<input
						className={fieldClass}
						maxLength={64}
						value={draft.unit}
						onChange={(e) => update({ unit: e.target.value })}
					/>
				</label>
				<label className="grid gap-1">
					Join policy
					<select
						className={fieldClass}
						value={draft.join_policy}
						onChange={(e) =>
							update({
								join_policy: e.target.value as ConstraintDraft['join_policy'],
								population:
									e.target.value === 'prohibit'
										? 'all_parents'
										: draft.population,
							})
						}
					>
						<option value="preaggregate">{policies.preaggregate}</option>
						<option value="prohibit">{policies.prohibit}</option>
						{candidate.cardinality === 'one_to_one' && (
							<option value="allow">{policies.allow}</option>
						)}
					</select>
				</label>
				<label className="grid gap-1">
					Population
					<select
						className={fieldClass}
						disabled={draft.join_policy === 'prohibit'}
						value={draft.population}
						onChange={(e) =>
							update({ population: e.target.value as ConstraintDraft['population'] })
						}
					>
						<option value="all_parents">{populations.all_parents}</option>
						<option value="matched">{populations.matched}</option>
					</select>
				</label>
				{column('Unit filter column', draft.unit_column_id, (id) =>
					update({ unit_column_id: id }),
				)}
				<fieldset className="col-span-full flex flex-wrap gap-4">
					<legend className="mb-1">Allowed aggregations</legend>
					{(['sum', 'avg', 'min', 'max', 'count'] as const).map((a) => (
						<label key={a} className="flex items-center gap-1">
							<input
								type="checkbox"
								checked={draft.aggregations.includes(a)}
								onChange={(e) =>
									update({
										aggregations: e.target.checked
											? [...draft.aggregations, a]
											: draft.aggregations.filter((item) => item !== a),
									})
								}
							/>
							{a.toUpperCase()}
						</label>
					))}
				</fieldset>
				{column('Issuer column (optional)', draft.issuer_column_id, (id) =>
					update({ issuer_column_id: id, issuer_value: null }),
				)}
				{draft.issuer_column_id && (
					<label className="grid gap-1">
						Issuer value
						<input
							className={fieldClass}
							maxLength={128}
							value={draft.issuer_value ?? ''}
							onChange={(e) => update({ issuer_value: e.target.value })}
						/>
					</label>
				)}
				<div className="col-span-full grid gap-3 sm:grid-cols-3">
					{column('Date column (optional)', draft.date_column_id, (id) =>
						update({ date_column_id: id, valid_from: null, valid_until: null }),
					)}
					{draft.date_column_id && (
						<>
							<label className="grid gap-1">
								Valid from (inclusive)
								<input
									type="date"
									className={fieldClass}
									value={draft.valid_from ?? ''}
									onChange={(e) => update({ valid_from: e.target.value || null })}
								/>
							</label>
							<label className="grid gap-1">
								Valid until (exclusive)
								<input
									type="date"
									className={fieldClass}
									value={draft.valid_until ?? ''}
									onChange={(e) =>
										update({ valid_until: e.target.value || null })
									}
								/>
							</label>
						</>
					)}
				</div>
				{!validPeriod && (
					<p className="col-span-full text-xs">
						Set at least one date. The end date must follow the start date.
					</p>
				)}
				{!distinct && (
					<p className="col-span-full text-xs">
						Choose distinct columns for the measure and each filter.
					</p>
				)}
			</fieldset>
			{preview.isError && <p role="alert">{preview.error.message}</p>}
			{review.isError && (
				<p role="alert">{review.error.message} Check the evidence and preview again.</p>
			)}
			{preview.isSuccess ? (
				<>
					<h4 className="font-semibold">
						Constraint preview · Version {preview.data.version.slice(0, 12)}
					</h4>
					<ConstraintRule rule={preview.data.rule} canReview />
					<Button theme={ButtonTheme.Secondary} onClick={() => preview.reset()}>
						Edit constraint
					</Button>
					<label className="grid gap-1">
						Decision
						<select
							className={fieldClass}
							value={action}
							onChange={(e) => setAction(e.target.value as typeof action)}
						>
							<option value="">Select a decision</option>
							{Object.entries(decisions).map(([key, name]) => (
								<option key={key} value={key}>
									{name}
								</option>
							))}
						</select>
					</label>
					<label className="grid gap-1">
						Rationale
						<textarea
							className={fieldClass}
							maxLength={2000}
							value={reason}
							onChange={(e) => setReason(e.target.value)}
						/>
					</label>
					<Button
						disabled={!action || !reason.trim() || review.isPending}
						onClick={() =>
							action &&
							setDecision({
								action,
								draft: preview.variables,
								version: preview.data.version,
								rationale: reason.trim(),
							})
						}
					>
						Record decision
					</Button>
				</>
			) : (
				<Button
					theme={ButtonTheme.Secondary}
					disabled={
						!terms.some((t) => t.id === draft.term_id) ||
						!draft.unit.trim() ||
						!draft.aggregations.length ||
						!distinct ||
						!validPeriod ||
						(!!draft.issuer_column_id && !draft.issuer_value?.trim())
					}
					loading={preview.isPending}
					onClick={() => preview.mutate({ ...draft, unit: draft.unit.trim() })}
				>
					Preview constraint
				</Button>
			)}
			{decision && (
				<ConfirmModal
					open
					title={decisions[decision.action]}
					tone={decision.action === 'reject' ? 'danger' : 'default'}
					message={
						<>
							This records your decision for version {decision.version.slice(0, 12)}.
							Approved constraints require separate verification and activation.
						</>
					}
					confirmLabel="Confirm decision"
					confirming={review.isPending}
					onConfirm={() => review.mutate(decision)}
					onCancel={() => {
						if (!review.isPending) setDecision(null);
					}}
				/>
			)}
		</>
	);
};
