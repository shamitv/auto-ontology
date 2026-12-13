// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import Link from 'next/link';
import { ResultChart } from '@/components/ResultChart';
import type { HistoryEntry, TableProfile } from '@/types/profiling';
import { Grid, Notice, Panel, Status, Values, cardClass, linkClass } from './Elements';
import { Findings } from './Findings';
import {
	comparison,
	display,
	historyTrend,
	isComplete,
	label,
	profilePath,
	time,
} from './presentation';

export const History = ({
	data,
	history,
	tablePath,
}: {
	data: TableProfile;
	history: HistoryEntry[];
	tablePath: string;
}) => {
	const { profile, segments, findings } = data;
	const compared = profile ? comparison(history, profile.run_id) : null;
	const chart = profile ? historyTrend(history, profile.run_id) : null;
	const periods = findings.filter((f) => ['calendar', 'effective', 'history'].includes(f.kind));
	return (
		<>
			<Panel
				title="Scan history"
				hint="Only compatible full snapshots can be compared. Choose a timestamp to inspect an earlier result."
			>
				{chart && <ResultChart spec={chart} />}
				{history.length ? (
					<Grid
						title="Table scan attempts"
						headers={[
							'Requested',
							'Coverage',
							'Status',
							'Snapshot',
							'Rows',
							'Metric version',
						]}
						rows={history.map((s) => [
							time(s.requested_at),
							<Status key="mode" value={s.mode} />,
							<div key="status">
								<Status value={s.status} />
								{s.failure_category && (
									<div className="text-xs">{label(s.failure_category)}</div>
								)}
							</div>,
							isComplete(s) ? (
								<Link
									key={s.run_id}
									href={profilePath(tablePath, 'history', s.run_id)}
									aria-current={s.run_id === profile?.run_id ? 'true' : undefined}
									className={linkClass + ' aria-current:underline'}
								>
									{time(s.snapshot_at)}
								</Link>
							) : (
								'—'
							),
							display(s.row_count),
							s.metric_version,
						])}
					/>
				) : (
					<Notice>No scan attempts for this table.</Notice>
				)}
			</Panel>
			{profile && (
				<Panel
					title="Changes since the previous snapshot"
					hint={
						compared
							? 'Compared with ' +
								time(compared.previous.snapshot_at) +
								'. Missingness is measured in percentage points.'
							: undefined
					}
				>
					{compared ? (
						<>
							<Values
								data={compared.changes}
								fields={{ row_count_delta: 'Change in row count' }}
							/>
							{compared.changes.columns.length > 0 && (
								<Grid
									title="Changes in measured columns"
									headers={[
										'Column',
										'Missing (pp)',
										'Median change',
										'P95 change',
										'Flag',
									]}
									rows={compared.changes.columns.map((c) => [
										c.name,
										display(c.missing_percentage_points),
										display(c.median_delta),
										display(c.p95_delta),
										c.flagged ? (
											<Status key="flag" value="check_missingness" />
										) : (
											'—'
										),
									])}
								/>
							)}
						</>
					) : (
						<Notice>
							No compatible earlier full snapshot is available for this selection.
						</Notice>
					)}
				</Panel>
			)}
			{segments.map((segment, i) => (
				<section key={i} className={cardClass}>
					<h2 className="font-semibold text-heading dark:text-zinc-100">
						{segment.measure} · {segment.dimensions.map((d) => d.name).join(' × ')}
					</h2>
					<p className="text-xs text-secondary dark:text-zinc-400">
						{[
							segment.period_grain,
							segment.time_basis,
							'Anonymous groups are local to this snapshot.',
						]
							.filter(Boolean)
							.join(' · ')}
					</p>
					{segment.groups.length ? (
						<Grid
							title="Measurements by segment"
							headers={[
								...segment.dimensions.map((d) => d.name),
								'Rows',
								'Mean',
								'Previous period',
								'Mean change',
							]}
							rows={segment.groups.map((g) => [
								...segment.dimensions.map((d) => display(g[d.key])),
								display(g.population_count),
								display(g.numeric.mean),
								display(g.previous_period_start),
								display(g.mean_change),
							])}
						/>
					) : (
						<Notice>{label(segment.unavailable_reason ?? 'no_groups')}</Notice>
					)}
				</section>
			))}
			{!!periods.length && (
				<Panel title="Coverage and mappings">
					<Findings items={periods} empty="No period comparisons." />
				</Panel>
			)}
		</>
	);
};
