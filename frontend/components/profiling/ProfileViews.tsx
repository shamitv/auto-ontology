// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { ResultChart } from '@/components/ResultChart';
import type { ColumnProfile, TableProfile } from '@/types/profiling';
import { Grid, Metrics, Notice, Panel, Values, fieldClass, linkClass } from './Elements';
import { display, distribution, label, percent, records } from './presentation';
import { Findings } from './Findings';

const columnName = (col: ColumnProfile) => (
	<span className="block min-w-28 [overflow-wrap:anywhere]">
		{col.name}
		<span className="block text-xs font-normal text-secondary dark:text-zinc-400">
			{col.data_type}
		</span>
	</span>
);

const Distribution = ({ column }: { column: ColumnProfile }) => {
	const { numeric, text, temporal, unavailable } = column.statistics;
	const chart = distribution(column);
	const gaps = records(temporal?.gaps);
	return (
		<Panel title={column.name} hint={column.data_type}>
			{column.withheld ? (
				<Notice>This column’s measurements are restricted.</Notice>
			) : (
				<>
					<Metrics
						items={[
							['Non-NULL', display(column.non_null_count)],
							['Populated', display(column.populated_count)],
							['Distinct', display(column.distinct_count)],
							['Repeated', display(column.repeated_count)],
						]}
					/>
					{numeric && (
						<Values
							data={numeric}
							fields={{
								min: 'Minimum',
								p05: '5th percentile',
								p25: '25th percentile',
								median: 'Median',
								p75: '75th percentile',
								p95: '95th percentile',
								max: 'Maximum',
								sum: 'Sum',
								mean: 'Mean',
								stddev_pop: 'Population SD',
								variance_pop: 'Variance',
								finite_count: 'Finite values',
								negative_count: 'Negative',
								zero_count: 'Zero',
							}}
						/>
					)}
					{numeric?.unavailable_reason && (
						<Notice>
							Numeric statistics unavailable · {label(numeric.unavailable_reason)}
						</Notice>
					)}
					{text && (
						<Values
							data={text}
							fields={{
								min_length: 'Shortest length',
								mean_length: 'Mean length',
								max_length: 'Longest length',
								leading_whitespace: 'Leading spaces',
								trailing_whitespace: 'Trailing spaces',
								uppercase: 'Uppercase',
								lowercase: 'Lowercase',
								mixed_case: 'Mixed case',
								digits_only: 'Digits only',
								letters_then_digits: 'Letters then digits',
							}}
						/>
					)}
					{temporal && (
						<Values
							data={temporal}
							fields={{
								earliest: 'Earliest',
								latest: 'Latest',
								time_basis: 'Time basis',
								observed_days: 'Observed days',
								gap_count: 'Gaps',
								unobserved_days: 'Unobserved days',
								future_count: 'Future values',
							}}
						/>
					)}
					{gaps.length > 0 && (
						<Grid
							title="Observed coverage gaps"
							headers={['First missing day', 'Last missing day', 'Days']}
							rows={gaps.map((g) => [
								display(g.first_day),
								display(g.last_day),
								display(g.missing_days),
							])}
						/>
					)}
					{temporal?.gaps_truncated === true && (
						<p>Only the first {gaps.length} gaps are shown.</p>
					)}
					{chart ? (
						<ResultChart spec={chart} />
					) : (
						<p className="text-xs text-secondary dark:text-zinc-400">
							Distribution unavailable ·{' '}
							{label(
								numeric?.histogram_unavailable_reason ??
									unavailable?.category ??
									'no_distribution',
							)}
						</p>
					)}
				</>
			)}
		</Panel>
	);
};

export const DataProfile = ({ data }: { data: TableProfile }) => {
	const [selected, setSelected] = useState('');
	const [filter, setFilter] = useState('');
	const { columns, profile } = data;
	const filtered = columns.filter((c) =>
		c.name.toLowerCase().includes(filter.trim().toLowerCase()),
	);
	const column = filtered.find((c) => c.column_id === selected) ?? filtered[0];
	if (!profile) return null;
	return (
		<>
			<Metrics
				items={[
					[
						profile.mode === 'full' ? 'Rows scanned' : 'Sample size',
						display(profile.row_count),
					],
					['Columns shown', display(columns.length)],
					[
						'Duplicate rows',
						profile.duplicate_row_count == null ? (
							<span className="text-xs font-normal">
								{label(profile.duplicate_unavailable_reason)}
							</span>
						) : (
							display(profile.duplicate_row_count)
						),
					],
					['Metric version', display(profile.metric_version)],
				]}
			/>
			{!columns.length ? (
				<Notice>Column measurements are unavailable for this snapshot.</Notice>
			) : (
				<Panel
					title="Column statistics"
					hint="Missing includes NULLs and blanks. The distinct percentage uses non-NULL values. Select a column to inspect its distribution."
				>
					<div className="flex flex-wrap items-center gap-3">
						<input
							aria-label="Filter columns"
							type="search"
							className={fieldClass + ' w-64 max-w-full'}
							placeholder="Filter columns"
							value={filter}
							onChange={(e) => setFilter(e.target.value)}
						/>
						<span className="text-xs text-secondary dark:text-zinc-400">
							{filtered.length} of {columns.length} columns
						</span>
					</div>
					{column ? (
						<>
							<div className="max-h-80 overflow-y-auto">
								<Grid
									title="Column measurements"
									headers={[
										'Column',
										'Missing',
										'Missing %',
										'Distinct',
										'Distinct %',
										'Repeated',
									]}
									rows={filtered.map((c) => {
										const select = (
											<button
												type="button"
												key={c.column_id}
												className={
													linkClass +
													' cursor-pointer text-left aria-pressed:underline'
												}
												aria-pressed={column === c}
												onClick={() => setSelected(c.column_id)}
											>
												{columnName(c)}
											</button>
										);
										if (c.withheld)
											return [select, 'Restricted', '—', '—', '—', '—'];
										return [
											select,
											display(c.missing_count),
											percent(c.missing_percentage),
											display(c.distinct_count),
											percent(
												c.distinct_ratio == null
													? null
													: c.distinct_ratio * 100,
											),
											display(c.repeated_count),
										];
									})}
								/>
							</div>
							<Distribution key={column.column_id} column={column} />
						</>
					) : (
						<Notice>No columns match this search.</Notice>
					)}
				</Panel>
			)}
		</>
	);
};

export const DataQuality = ({ data }: { data: TableProfile }) => {
	const { columns, findings } = data;
	const byMissing = columns
		.filter((c) => !c.withheld && c.missing_count != null && c.missing_count > 0)
		.sort((a, b) => (b.missing_count ?? 0) - (a.missing_count ?? 0));
	return (
		<>
			{!!byMissing.length && (
				<ResultChart
					spec={{
						type: 'hbar',
						title: 'Columns with missing values',
						subtitle: 'Up to ten measured columns, ranked by NULL and blank counts.',
						x: { key: 'column', label: 'Column' },
						series: [{ key: 'missing', label: 'Missing values', color: 'amber' }],
						data: byMissing
							.slice(0, 10)
							.map((c) => ({ column: c.name, missing: c.missing_count })),
					}}
				/>
			)}
			<Panel
				title="Completeness and outliers"
				hint="Zero is an observed value. Empty and whitespace-only strings are blanks. A dash marks a measurement that is unavailable."
			>
				{columns.length ? (
					<Grid
						title="Missing and measured values"
						headers={[
							'Column',
							'NULL',
							'Empty',
							'Whitespace',
							'Blanks',
							'Zero',
							'Outliers',
						]}
						rows={columns.map((c) =>
							c.withheld
								? [columnName(c), 'Restricted', '—', '—', '—', '—', '—']
								: [
										columnName(c),
										display(c.null_count),
										display(c.empty_count),
										display(c.whitespace_count),
										c.unavailable.empty_count === 'non_text'
											? '—'
											: display(c.blank_count),
										display(c.statistics.numeric?.zero_count),
										c.statistics.numeric?.outliers?.unavailable_reason
											? label(
													c.statistics.numeric.outliers
														.unavailable_reason,
												)
											: display(c.statistics.numeric?.outliers?.count),
									],
						)}
					/>
				) : (
					<Notice>No column counts are available.</Notice>
				)}
			</Panel>
			<Panel
				title="Record coverage"
				hint="Independent comparisons distinguish absent records from missing fields."
			>
				<Findings
					items={findings.filter((f) =>
						['quality', 'calendar', 'replay', 'promotion', 'inventory'].includes(
							f.kind,
						),
					)}
					empty="No coverage checks are available for this snapshot."
				/>
			</Panel>
		</>
	);
};
