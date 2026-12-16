// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import type { ReactNode } from 'react';
import { SkeletonCard } from '@/common/Skeleton';
import { Button } from '@/common/Button';
import { ButtonTheme, Size } from '@/enums/button';
import type { Aggregate } from '@/types/profiling';
import { display, label } from './presentation';

export const fieldClass =
	'min-w-0 rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm text-heading focus-visible:outline-2 focus-visible:outline-lime-600 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100';
export const linkClass =
	'font-medium text-[#426e00] underline-offset-4 hover:underline dark:text-[#a3d63a]';

export const Loading = () => (
	<div role="status" aria-label="Loading profile evidence">
		<SkeletonCard />
	</div>
);

export const Notice = ({ children, retry }: { children: ReactNode; retry?: () => void }) => (
	<div
		role={retry ? 'alert' : 'status'}
		className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-200 bg-zinc-50 p-4 text-sm text-body dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300"
	>
		<span>{children}</span>
		{retry && (
			<Button size={Size.SMALL} theme={ButtonTheme.Secondary} onClick={retry}>
				Try again
			</Button>
		)}
	</div>
);

export const Status = ({ value }: { value: string }) => {
	const tone = [
		'succeeded',
		'supported',
		'verified',
		'approve',
		'approved',
		'active',
		'full',
	].includes(value)
		? 'bg-[#76b900]/10 text-[#426e00] dark:text-[#a3d63a]'
		: [
					'failed',
					'contradicted',
					'reject',
					'rejected',
					'revoked',
					'suspended',
					'blocked',
			  ].includes(value)
			? 'bg-red-50 text-red-700 dark:bg-red-950/50 dark:text-red-300'
			: [
						'ambiguous',
						'partial',
						'insufficient_evidence',
						'request_evidence',
						'evidence_requested',
						'sampled',
				  ].includes(value)
				? 'bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
				: 'bg-zinc-100 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300';
	return (
		<span
			className={`inline-flex w-fit items-center rounded-md px-2 py-1 text-xs font-medium ${tone}`}
		>
			{value === 'approve'
				? 'Approved'
				: value === 'reject'
					? 'Rejected'
					: value === 'request_evidence'
						? 'Evidence requested'
						: label(value)}
		</span>
	);
};

export const Panel = ({
	title,
	hint,
	children,
}: {
	title: string;
	hint?: ReactNode;
	children: ReactNode;
}) => (
	<section className="space-y-3">
		<div>
			<h2 className="font-semibold text-heading dark:text-zinc-100">{title}</h2>
			{hint && (
				<p className="mt-1 text-xs leading-5 text-secondary dark:text-zinc-400">{hint}</p>
			)}
		</div>
		{children}
	</section>
);

export const Metrics = ({ items }: { items: [string, ReactNode][] }) =>
	items.length ? (
		<dl className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,9rem),1fr))] gap-px overflow-hidden rounded-xl border border-zinc-200 bg-zinc-200 dark:border-zinc-700 dark:bg-zinc-700">
			{items.map(([name, value]) => (
				<div key={name} className="bg-white px-4 py-3 dark:bg-zinc-900">
					<dt className="text-xs text-secondary dark:text-zinc-400">{name}</dt>
					<dd className="mt-1 text-base font-semibold tabular-nums text-heading [overflow-wrap:anywhere] dark:text-zinc-100">
						{value}
					</dd>
				</div>
			))}
		</dl>
	) : null;

export const Values = ({ data, fields }: { data: Aggregate; fields: Record<string, string> }) => (
	<Metrics
		items={Object.entries(fields)
			.filter(([key]) => Object.hasOwn(data, key))
			.map(([key, name]) => [name, display(data[key])])}
	/>
);

/** A region with a name and focus target keeps wide tables keyboard-scrollable. */
export const Grid = ({
	title,
	headers,
	rows,
}: {
	title: string;
	headers: string[];
	rows: ReactNode[][];
}) => (
	<div
		role="region"
		aria-label={title}
		tabIndex={0}
		className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-700"
	>
		<table className="w-full text-left text-sm tabular-nums text-body dark:text-zinc-200">
			<caption className="sr-only">{title}</caption>
			<thead className="bg-zinc-50 text-xs text-secondary dark:bg-zinc-900 dark:text-zinc-400">
				<tr>
					{headers.map((h, i) => (
						<th
							key={i}
							scope="col"
							className="whitespace-nowrap px-4 py-2.5 font-medium"
						>
							{h}
						</th>
					))}
				</tr>
			</thead>
			<tbody className="divide-y divide-zinc-100 dark:divide-zinc-800">
				{rows.map(([first, ...cells], index) => (
					<tr key={index} className="hover:bg-zinc-50 dark:hover:bg-zinc-900/50">
						<th
							scope="row"
							className="px-4 py-3 font-medium text-heading dark:text-zinc-100"
						>
							{first}
						</th>
						{cells.map((v, i) => (
							<td key={i} className="px-4 py-3">
								{v}
							</td>
						))}
					</tr>
				))}
			</tbody>
		</table>
	</div>
);

export const cardClass = 'space-y-3 rounded-xl border border-zinc-200 p-4 dark:border-zinc-700';
