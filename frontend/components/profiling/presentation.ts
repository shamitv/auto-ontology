// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import type {
	Aggregate,
	ColumnProfile,
	HistoryEntry,
	Hypothesis,
	Snapshot,
} from '@/types/profiling';
import type { ChartSpec } from '../ResultChart/types';

export const views = {
	overview: 'Data Profile',
	quality: 'Data Quality',
	relationships: 'Relationships',
	history: 'Historical Analysis',
	rules: 'Business Rules',
	review: 'Review Queue',
};

export type View = keyof typeof views;
export const selectedView = (key: string | null): View =>
	key && Object.hasOwn(views, key) ? (key as View) : 'overview';

export const profilePath = (tablePath: string, view: View, runId?: string) =>
	`${tablePath}&profile=${view}${runId ? '&run_id=' + encodeURIComponent(runId) : ''}`;

const timeFormat = new Intl.DateTimeFormat('en-GB', {
	timeZone: 'UTC',
	day: 'numeric',
	month: 'short',
	year: 'numeric',
	hour: '2-digit',
	minute: '2-digit',
	second: '2-digit',
});
export const time = (date: string | null) =>
	date ? timeFormat.format(new Date(date)) + ' UTC' : 'No snapshot';

const numbers = new Intl.NumberFormat('en-US', { maximumFractionDigits: 6 });
export const display = (value: unknown): string => {
	if (typeof value === 'number' && Number.isFinite(value))
		return Number.isSafeInteger(value) ? numbers.format(value) : String(value);
	if (typeof value === 'string' && value) return value;
	if (typeof value === 'boolean') return value ? 'Yes' : 'No';
	return '—';
};

export const percent = (value: unknown) => {
	if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
	if (value > 0 && value < 0.01) return '<0.01%';
	if (value < 100 && value > 99.99) return '>99.99%';
	return value.toLocaleString('en-US', { maximumFractionDigits: 2 }) + '%';
};

export const label = (key?: string | null) =>
	key ? key[0].toUpperCase() + key.slice(1).replaceAll('_', ' ') : 'Unavailable';

export const object = (value: unknown): Aggregate =>
	value && typeof value === 'object' && !Array.isArray(value) ? (value as Aggregate) : {};
export const records = (value: unknown): Aggregate[] =>
	Array.isArray(value) ? value.map(object) : [];
export const names = (value: unknown) =>
	Array.isArray(value) ? value.filter((v) => typeof v === 'string').join(' · ') : '';

export const isComplete = (s: Snapshot | null) => s?.status === 'succeeded' && !!s.snapshot_at;
export const snapshotTitle = (s: Snapshot) =>
	`${s.mode === 'full' ? 'Full' : 'Sampled'} · ${time(s.snapshot_at ?? s.requested_at)}`;

/** Only the backend can establish compatible schema, version and coverage. */
export const comparison = (history: HistoryEntry[], runId: string) => {
	const selected = history.find((entry) => entry.run_id === runId);
	const changes = selected?.changes;
	if (selected?.mode !== 'full' || !changes || !isComplete(selected)) return null;
	const previous = history.find((entry) => entry.run_id === changes.previous_run_id);
	if (
		!previous ||
		!isComplete(previous) ||
		previous.mode !== selected.mode ||
		previous.metric_version !== selected.metric_version
	)
		return null;
	return { previous, changes };
};

/** Follow the server's comparison chain rather than connecting adjacent attempts. */
export const historyTrend = (history: HistoryEntry[], runId: string): ChartSpec | null => {
	let entry = history.find((row) => row.run_id === runId);
	const seen = new Set<string>();
	const points = [];
	while (
		entry?.mode === 'full' &&
		isComplete(entry) &&
		entry.row_count !== null &&
		!seen.has(entry.run_id) &&
		points.length < 12
	) {
		seen.add(entry.run_id);
		points.push({ snapshot: time(entry.snapshot_at), rows: entry.row_count });
		entry = comparison(history, entry.run_id)?.previous;
	}
	if (points.length < 2) return null;
	return {
		type: 'line',
		title: 'Rows across full scans',
		subtitle: 'Up to 12 compatible snapshots ending at the selected scan.',
		x: { key: 'snapshot', label: 'Snapshot' },
		series: [{ key: 'rows', label: 'Rows', color: 'green' }],
		data: points.reverse(),
	};
};

export const distribution = (column: ColumnProfile): ChartSpec | null => {
	if (column.withheld) return null;
	const bins = column.statistics.numeric?.histogram;
	const ranks = column.statistics.category?.ranked_counts;
	if (!bins?.length && !ranks?.length) return null;
	return {
		type: 'bar',
		title: bins?.length ? 'Value distribution' : 'Category frequencies',
		subtitle: bins?.length
			? 'Each bin includes its lower bound. The final bin includes both bounds.'
			: 'Ranked by frequency. Labels are withheld.',
		x: { key: 'bucket', label: bins?.length ? 'Interval' : 'Rank' },
		series: [{ key: 'rows', label: 'Rows', color: 'green' }],
		data: bins?.length
			? bins.map((b) => ({
					bucket: '[' + b.lower + ', ' + b.upper + (b.upper_inclusive ? ']' : ')'),
					rows: b.count,
				}))
			: (ranks ?? []).map((n, i) => ({ bucket: String(i + 1), rows: n })),
	};
};

export const formula = ({ formula: f, kind, id }: Hypothesis) => {
	const measure = f.measure ?? 'updates';
	switch (f.operation) {
		case 'sum':
			return `Sum of ${measure}`;
		case 'latest':
			return `Latest ${measure}`;
		case 'first':
			return `First ${measure}`;
		case 'maximum':
			return `Maximum ${measure}`;
		case 'report_by_month':
			return `Report by ${f.date ?? 'month'}`;
		case 'allocate':
			return 'Allocate a basket discount · ' + id.slice(0, 8);
		default:
			return label(f.operation ?? kind);
	}
};

export const reviewable = (rule: Hypothesis) => rule.current && !rule.review_action;
export const approvable = (rule: Hypothesis) =>
	reviewable(rule) &&
	rule.verdict === 'supported' &&
	rule.kind === 'experiment' &&
	['sum', 'latest', 'first', 'maximum'].includes(rule.formula.operation ?? '');
