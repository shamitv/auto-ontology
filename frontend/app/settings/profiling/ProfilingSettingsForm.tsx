// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

'use client';

import { useState } from 'react';
import { useQuery, useQueryClient, useMutation } from '@tanstack/react-query';
import { jobs } from '@/api/profilingJobs';
import type { ProfilingSettings } from '@/types/profilingJobs';
import { Button } from '@/common/Button';
import { Toggle } from '@/common/Toggle';
import { ButtonTheme } from '@/enums/button';

const switches = [
	[
		'profiling_enabled',
		'Manual profiling and discovery',
		'Allow administrators to run scans and check business rules from table details. Turning this off stops pending work.',
	],
	[
		'summaries_enabled',
		'Profile summaries',
		'Let semantic compilation use eligible full profiles from the past 24 hours. Existing terms and certifications are preserved.',
	],
	[
		'model_proposals_enabled',
		'Model suggestions',
		'Allow administrators to request competing interpretations for an experiment. Each run still needs an explicit opt-in.',
	],
] as const;
const limits = [
	['statement_timeout_s', 'SQL statement timeout', 'seconds', 120],
	['item_timeout_s', 'Table or comparison timeout', 'seconds', 600],
	['statement_budget', 'Discovery run budget', 'statements', 100],
] as const;

export const ProfilingSettingsForm = () => {
	const client = useQueryClient();
	const key = ['profiling', 'settings'];
	const query = useQuery({ queryKey: key, queryFn: jobs.settings, retry: false });
	const [draft, setDraft] = useState<ProfilingSettings | null>(null);
	const save = useMutation({
		mutationFn: jobs.save,
		onSuccess: (value) => {
			client.setQueryData(key, value);
			setDraft(null);
		},
	});
	const values = draft ?? query.data;
	if (!values)
		return (
			<p className="p-6 text-sm" role="status">
				{query.error?.message ?? 'Loading profiling settings…'}
			</p>
		);
	const update = (changes: Partial<ProfilingSettings>) => {
		setDraft({ ...values, ...changes });
		save.reset();
	};
	return (
		<div className="h-full overflow-auto p-6">
			<form
				className="mx-auto max-w-2xl space-y-6 text-sm text-body"
				onSubmit={(event) => {
					event.preventDefault();
					save.mutate(values);
				}}
			>
				<header>
					<h1 className="text-xl font-semibold text-heading">
						Profiling &amp; Discovery
					</h1>
					<p className="mt-2 text-secondary">
						Open a PostgreSQL table in Data and choose Table discovery to start a scan.
						Saving these settings starts no jobs.
					</p>
				</header>
				<fieldset
					className="divide-y divide-zinc-200 rounded-xl border border-zinc-200 px-5 dark:divide-zinc-700 dark:border-zinc-700"
					disabled={save.isPending}
				>
					<legend className="sr-only">Enabled features</legend>
					{switches.map(([field, title, description]) => (
						<div key={field} className="flex items-start justify-between gap-6 py-4">
							<div>
								<div className="font-medium text-heading">{title}</div>
								<p id={field} className="mt-1 text-secondary">
									{description}
								</p>
							</div>
							<Toggle
								checked={values[field]}
								disabled={save.isPending}
								aria-label={title}
								aria-describedby={field}
								onChange={(checked) => update({ [field]: checked })}
							/>
						</div>
					))}
				</fieldset>
				<fieldset disabled={save.isPending}>
					<legend className="text-base font-semibold text-heading">Run limits</legend>
					<p className="mt-1 mb-3 text-secondary">
						Limits apply to new requests. Each connection processes one run at a time.
					</p>
					{limits.map(([field, title, unit, max]) => (
						<label
							key={field}
							className="flex flex-wrap items-center justify-between gap-2 py-2"
						>
							<span>{title}</span>
							<span className="flex items-center gap-3">
								<input
									className="w-24 rounded-lg border border-zinc-300 bg-transparent px-2 py-1.5 text-right tabular-nums dark:border-zinc-600"
									aria-label={title}
									type="number"
									required
									min={1}
									max={max}
									value={values[field] || ''}
									onChange={(e) => update({ [field]: Number(e.target.value) })}
								/>
								<span className="w-36 text-xs text-secondary">
									{unit} · max {max}
								</span>
							</span>
						</label>
					))}
				</fieldset>
				<div className="flex flex-wrap items-center justify-end gap-3 border-t border-zinc-200 pt-5 dark:border-zinc-700">
					<span role="status" className="mr-auto">
						{save.error?.message ?? (save.isSuccess ? 'Settings saved.' : '')}
					</span>
					<Button
						theme={ButtonTheme.Secondary}
						disabled={!draft || save.isPending}
						onClick={() => {
							setDraft(null);
							save.reset();
						}}
					>
						Discard
					</Button>
					<Button
						type="submit"
						loading={save.isPending}
						disabled={!draft || save.isPending}
					>
						Save changes
					</Button>
				</div>
			</form>
		</div>
	);
};
