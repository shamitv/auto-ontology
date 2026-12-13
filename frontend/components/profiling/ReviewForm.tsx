// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { profilingApi } from '@/api/profiling';
import type {
	Binding,
	DefinitionPreview,
	Evidence,
	ReviewReceipt,
	ReviewRequest,
} from '@/types/profiling';
import { Button } from '@/common/Button';
import { ButtonTheme } from '@/enums/button';
import { ConfirmModal } from '@/common/modal';
import { approvable, display, formula, names, records } from './presentation';
import { fieldClass, Grid, Notice, Values } from './Elements';

const decisions = {
	approve: 'Approve definition',
	reject: 'Reject interpretation',
	request_evidence: 'Request evidence',
};

const Preview = ({ preview }: { preview: DefinitionPreview }) => {
	const { contract } = preview;
	const joins = records(contract.allowed_joins);
	return (
		<div className="space-y-3">
			<h4 className="font-semibold">Definition preview</h4>
			<Values
				data={contract}
				fields={{
					term: 'Term',
					database_name: 'Source',
					unit: 'Unit',
					time_basis: 'Time basis',
					period_start: 'Observation period',
					valid_from: 'Valid from',
					valid_until: 'Valid until (exclusive)',
				}}
			/>
			<p>Grain · {names(contract.grain) || '—'}</p>
			{joins.length > 0 && (
				<Grid
					title="Permitted joins"
					headers={['Source', 'Ordered columns', 'Destination', 'Ordered columns']}
					rows={joins.map((j) => [
						display(j.left),
						names(j.left_keys),
						display(j.right),
						names(j.right_keys),
					])}
				/>
			)}
			<details>
				<summary className="cursor-pointer font-medium">
					Review definition details and hash
				</summary>
				<code className="block break-all py-2 text-xs">{preview.definition_hash}</code>
				<pre
					className="max-h-72 overflow-auto rounded-md bg-zinc-50 p-3 text-xs dark:bg-zinc-900"
					tabIndex={0}
				>
					{JSON.stringify(contract, null, 2)}
				</pre>
			</details>
		</div>
	);
};

export const ReviewForm = ({
	rule,
	onSaved,
	reload,
}: {
	rule: Evidence;
	onSaved: (receipt: ReviewReceipt) => void;
	reload: () => void;
}) => {
	const [action, setAction] = useState<ReviewRequest['action'] | ''>('');
	const [term, setTerm] = useState('');
	const [question, setQuestion] = useState('');
	const [aliases, setAliases] = useState('');
	const [reason, setReason] = useState('');
	const [decision, setDecision] = useState<ReviewRequest | null>(null);
	const preview = useMutation({
		mutationFn: (binding: Binding) => profilingApi.preview(rule.id, binding),
		gcTime: 0,
		retry: false,
		onError: reload,
	});
	const review = useMutation({
		mutationFn: (request: ReviewRequest) => profilingApi.review(rule.id, request),
		gcTime: 0,
		retry: false,
		onSuccess: (receipt) => {
			setDecision(null);
			onSaved(receipt);
		},
		onError: () => {
			setDecision(null);
			preview.reset();
			reload();
		},
	});
	if (review.isSuccess) return null;
	const aliasList = aliases
		.split('\n')
		.map((a) => a.trim())
		.filter(Boolean);
	const binding: Binding = {
		term_id: term,
		question: question.trim(),
		aliases: aliasList,
		version: rule.version,
	};
	const canApprove = approvable(rule) && rule.terms.length > 0;
	const canPreview =
		!!term &&
		!!binding.question &&
		aliasList.length <= 16 &&
		aliasList.every((a) => a.length <= 512);
	const ready =
		action && (action !== 'approve' || (canApprove && preview.isSuccess)) && reason.trim();
	const prepare = () => {
		if (!ready || !action) return;
		const base = { version: rule.version, rationale: reason.trim() };
		if (action !== 'approve') setDecision({ ...base, action });
		else if (preview.isSuccess)
			setDecision({
				...base,
				action,
				binding: preview.variables,
				definition_hash: preview.data.definition_hash,
			});
	};
	return (
		<section className="space-y-4 border-t border-zinc-200 pt-4 dark:border-zinc-700">
			<h3 className="font-semibold text-heading dark:text-zinc-100">Record a decision</h3>
			{!canApprove && (
				<Notice>
					{approvable(rule)
						? 'Approval requires a term mapped to a participating table.'
						: 'Only supported, reproducible interpretations can be approved.'}
				</Notice>
			)}
			<label className="grid gap-1.5 font-medium">
				Decision
				<select
					className={fieldClass}
					value={action}
					disabled={review.isPending || preview.isPending}
					onChange={(e) => {
						setAction(e.target.value as typeof action);
						preview.reset();
						review.reset();
					}}
				>
					<option value="">Choose a decision</option>
					{canApprove && <option value="approve">{decisions.approve}</option>}
					<option value="request_evidence">{decisions.request_evidence}</option>
					<option value="reject">{decisions.reject}</option>
				</select>
			</label>
			{action === 'approve' && canApprove && (
				<>
					<fieldset
						disabled={preview.isPending || preview.isSuccess}
						className="grid min-w-0 gap-3"
					>
						<label className="grid gap-1">
							Linked term
							<select
								className={fieldClass}
								value={term}
								onChange={(e) => setTerm(e.target.value)}
							>
								<option value="">Select a term</option>
								{rule.terms.map((t) => (
									<option key={t.id} value={t.id}>
										{t.name}
									</option>
								))}
							</select>
						</label>
						<label className="grid gap-1">
							Reviewed question
							<input
								className={fieldClass}
								value={question}
								maxLength={512}
								onChange={(e) => setQuestion(e.target.value)}
							/>
						</label>
						<label className="grid gap-1">
							Aliases (optional, one per line)
							<textarea
								className={fieldClass}
								rows={2}
								value={aliases}
								onChange={(e) => setAliases(e.target.value)}
							/>
						</label>
						<p className="text-xs text-secondary dark:text-zinc-400">
							Use up to 16 aliases. Leave issuer and month qualifiers out of the
							question and aliases.
						</p>
					</fieldset>
					{preview.isError && (
						<p role="alert" className="text-red-700 dark:text-red-300">
							{preview.error.message}
						</p>
					)}
					{preview.isSuccess ? (
						<>
							<Preview preview={preview.data} />
							<Button theme={ButtonTheme.Secondary} onClick={() => preview.reset()}>
								Edit definition
							</Button>
						</>
					) : (
						<Button
							theme={ButtonTheme.Secondary}
							disabled={!canPreview || preview.isPending}
							loading={preview.isPending}
							onClick={() => preview.mutate(binding)}
						>
							Preview definition
						</Button>
					)}
				</>
			)}
			{action && (
				<label className="grid gap-1.5">
					Rationale
					<textarea
						className={fieldClass}
						value={reason}
						rows={3}
						maxLength={4000}
						onChange={(e) => setReason(e.target.value)}
					/>
				</label>
			)}
			{review.isError && (
				<p role="alert" className="text-red-700 dark:text-red-300">
					{review.error.message} Check the current evidence before trying again.
				</p>
			)}
			{action && (
				<Button disabled={!ready || review.isPending} onClick={prepare}>
					{decisions[action]}
				</Button>
			)}
			{decision && (
				<ConfirmModal
					open
					title={decisions[decision.action]}
					tone={decision.action === 'reject' ? 'danger' : 'default'}
					message={
						<>
							<span className="font-medium">{formula(rule)}</span> · This records a
							decision for this version. Publication requires a separate verification
							and activation.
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
		</section>
	);
};
