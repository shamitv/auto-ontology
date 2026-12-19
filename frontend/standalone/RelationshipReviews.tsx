// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { useMutation, useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { relationshipReviewsApi } from '@/api/relationshipReviews';
import type {
	RelationshipReview,
	RelationshipCandidate,
	ReviewAction,
} from '@/types/relationshipReviews';

const column = (item: RelationshipReview | RelationshipCandidate) =>
	[item.schema_name, item.table_name, item.column_name].filter(Boolean).join('.');

const count = (n: number | null) => n?.toLocaleString() ?? 'Unknown';
const difference = (a: number | null, b: number | null) =>
	a === null || b === null ? 'Unknown' : count(a - b);

const Comparison = ({
	source,
	review,
	refresh,
}: {
	source: string;
	review: RelationshipReview;
	refresh: () => Promise<unknown>;
}) => {
	const [choice, setChoice] = useState<{
		item: RelationshipCandidate;
		action: ReviewAction;
		version: string;
	} | null>(null);
	const decision = useMutation({
		mutationFn: relationshipReviewsApi.decide,
		onSettled: async () => {
			setChoice(null);
			await refresh();
		},
	});
	const pending = review.candidates.filter((item) => item.status === 'pending').length;
	return (
		<details className="border-t border-divider py-3">
			<summary className="cursor-pointer break-words font-medium">
				{column(review)}{' '}
				<span className="ml-2 font-normal text-secondary">
					{pending ? pending + ' pending' : 'Reviewed'}
				</span>
			</summary>
			<p className="mb-3 mt-2 text-xs text-secondary">
				Checked {new Date(review.observed_at).toLocaleString()}. Match counts exclude null
				child values.
			</p>
			{review.candidates.length ? (
				<div className="overflow-x-auto">
					<table className="w-full text-left text-xs tabular-nums">
						<caption className="sr-only">Possible parents of {column(review)}</caption>
						<thead className="text-secondary">
							<tr>
								{[
									'Parent column',
									'Unique',
									'Matched / rows',
									'Distinct values',
									'Lost',
									'Extra',
									'Decision',
								].map((label) => (
									<th key={label} scope="col" className="px-2 py-2">
										{label}
									</th>
								))}
							</tr>
						</thead>
						<tbody>
							{review.candidates.map((item) => (
								<tr key={item.attribute_id} className="border-t border-divider">
									<th
										scope="row"
										className="min-w-40 max-w-64 break-words px-2 py-3"
									>
										{column(item)}
										<span className="mt-1 block font-normal text-secondary">
											{item.reason}
										</span>
									</th>
									<td className="px-2">
										{item.unique === null
											? 'Unknown'
											: item.unique
												? 'Yes'
												: 'No'}
									</td>
									<td className="whitespace-nowrap px-2">
										{count(item.matched)} / {count(item.non_null)}
									</td>
									<td className="px-2">{count(item.distinct_values)}</td>
									<td className="px-2">
										{difference(item.non_null, item.matched)}
									</td>
									<td className="px-2">
										{difference(item.joined, item.matched)}
									</td>
									<td className="px-2">
										{item.status !== 'pending' ? (
											<span className="capitalize">{item.status}</span>
										) : (
											<div className="flex gap-3">
												<button
													type="button"
													className="font-semibold text-link disabled:opacity-50"
													disabled={
														decision.isPending || !item.can_approve
													}
													onClick={() =>
														setChoice({
															item,
															version: review.version,
															action: 'approve',
														})
													}
												>
													Approve
												</button>
												<button
													type="button"
													className="font-semibold text-error-text disabled:opacity-50"
													disabled={decision.isPending}
													onClick={() =>
														setChoice({
															item,
															version: review.version,
															action: 'reject',
														})
													}
												>
													Reject
												</button>
											</div>
										)}
									</td>
								</tr>
							))}
						</tbody>
					</table>
				</div>
			) : (
				<p>No current matches.</p>
			)}
			{choice && choice.version === review.version && (
				<div className="mt-3 rounded-lg bg-surface-system p-3">
					<p className="break-words">
						{choice.action === 'approve'
							? 'Use ' +
								column(choice.item) +
								' for joins and set aside other pending choices?'
							: 'Exclude ' +
								column(choice.item) +
								' from joins? Other candidates will stay unchanged.'}
					</p>
					<div className="mt-3 flex items-center gap-4">
						<button
							type="button"
							disabled={decision.isPending}
							className="rounded-lg bg-action-button px-3 py-2 font-semibold text-on-button disabled:opacity-50"
							onClick={() =>
								decision.mutate({
									database_name: source,
									child_id: review.child_id,
									version: choice.version,
									attribute_id: choice.item.attribute_id,
									action: choice.action,
								})
							}
						>
							{decision.isPending
								? 'Checking…'
								: choice.action === 'approve'
									? 'Confirm approval'
									: 'Confirm rejection'}
						</button>
						<button
							type="button"
							disabled={decision.isPending}
							onClick={() => setChoice(null)}
						>
							Cancel
						</button>
					</div>
				</div>
			)}
			{decision.error && (
				<p className="mt-2 text-error-text" role="alert">
					{decision.error.message}
				</p>
			)}
			{review.history.length > 0 && (
				<details className="mt-2 text-xs text-secondary">
					<summary className="cursor-pointer">Decision history</summary>
					<ul className="mt-2 space-y-1">
						{review.history.map((event) => (
							<li key={event.at}>
								{new Date(event.at).toLocaleString()} ·{' '}
								{event.action === 'approve' ? 'Approved' : 'Rejected'}{' '}
								{column(event.candidate)} · {count(event.candidate.matched)} of{' '}
								{count(event.candidate.non_null)} matched
							</li>
						))}
					</ul>
				</details>
			)}
		</details>
	);
};

export const RelationshipReviews = ({ source }: { source: string }) => {
	const query = useQuery({
		queryKey: ['relationship-reviews', source],
		queryFn: () => relationshipReviewsApi.list(source),
	});
	const reviews = query.data ?? [];
	if (query.isError)
		return (
			<div role="alert">
				Could not load relationship reviews.{' '}
				<button type="button" className="text-link" onClick={() => query.refetch()}>
					Retry
				</button>
			</div>
		);
	if (!reviews.length) return null;
	const pending = reviews.filter((row) =>
		row.candidates.some((item) => item.status === 'pending'),
	).length;
	return (
		<details className="my-1 rounded-lg border border-divider px-4 py-3">
			<summary className="cursor-pointer font-semibold text-link">
				Review relationships · {pending} {pending === 1 ? 'column' : 'columns'} pending
			</summary>
			<div className="my-3 flex flex-wrap items-baseline justify-between gap-2">
				<p className="max-w-xl text-secondary">
					Pending candidates stay out of joins. Approval requires a unique parent and
					exactly one match for every non-null row.
				</p>
				<button
					type="button"
					disabled={query.isFetching}
					onClick={() => query.refetch()}
					className="text-link"
				>
					Refresh queue
				</button>
			</div>
			{reviews.map((review) => (
				<Comparison
					key={review.child_id}
					source={source}
					review={review}
					refresh={() => query.refetch()}
				/>
			))}
		</details>
	);
};
