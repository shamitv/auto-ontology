// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import type { ColumnProfile, HistoryEntry, Hypothesis } from '@/types/profiling';
import {
	approvable,
	comparison,
	display,
	distribution,
	formula,
	historyTrend,
	isComplete,
	percent,
	profilePath,
	reviewable,
	selectedView,
	snapshotTitle,
	views,
} from './presentation';

const snapshot: HistoryEntry = {
	run_id: 'latest',
	mode: 'full',
	status: 'succeeded',
	snapshot_at: '2026-01-02T00:30:00+05:30',
	requested_at: '2026-01-01T11:00:00Z',
	row_count: 20,
	metric_version: 3,
	duplicate_row_count: 0,
	duplicate_unavailable_reason: null,
	failure_category: null,
	changes: { previous_run_id: 'prior', row_count_delta: -5, columns: [] },
};

describe('snapshot selection', () => {
	it('keeps table and snapshot identities in every dashboard link', () => {
		const path = '/data?focus=db%7Cschema%7Ctable';
		for (const view of Object.keys(views)) {
			const url = new URL(
				profilePath(path, selectedView(view), 'run&profile=rules'),
				'https://example.test',
			);
			expect(url.searchParams.get('focus')).toBe('db|schema|table');
			expect(url.searchParams.getAll('profile')).toEqual([view]);
			expect(url.searchParams.get('run_id')).toBe('run&profile=rules');
		}
		expect(selectedView('__proto__')).toBe('overview');
		expect(profilePath(path, 'history')).toBe(path + '&profile=history');
	});
	it('shows UTC coverage and refuses to select an unsuccessful or undated attempt', () => {
		expect(snapshotTitle(snapshot)).toContain('Full · 1 Jan 2026, 19:00:00 UTC');
		expect(snapshotTitle({ ...snapshot, mode: 'sampled' })).toMatch(/^Sampled/);
		for (const status of ['queued', 'running', 'failed', 'cancelled', 'withheld', 'skipped']) {
			expect(isComplete({ ...snapshot, status })).toBe(false);
		}
		expect(isComplete({ ...snapshot, snapshot_at: null })).toBe(false);
	});
	it('uses only server-paired, compatible full snapshots despite intervening failures', () => {
		const prior = { ...snapshot, run_id: 'prior', changes: null };
		const failed = { ...snapshot, run_id: 'failed', changes: null, status: 'failed' };
		expect(comparison([snapshot, failed, prior], 'latest')?.previous).toEqual(prior);
		expect(comparison([snapshot, failed], 'latest')).toBeNull();
		for (const change of [
			{ mode: 'sampled' as const },
			{ metric_version: 2 },
			{ status: 'withheld' },
		]) {
			expect(comparison([snapshot, { ...prior, ...change }], 'latest')).toBeNull();
		}
		expect(comparison([{ ...snapshot, changes: null }, prior], 'latest')).toBeNull();
	});
	it('connects only compatible full counts to the selected snapshot', () => {
		const prior = { ...snapshot, run_id: 'prior', row_count: 25, changes: null };
		const sampled = { ...snapshot, run_id: 'sample', mode: 'sampled' as const, row_count: 500 };
		const rows = [snapshot, sampled, prior];
		expect(historyTrend(rows, 'latest')?.data.map((p) => p.rows)).toEqual([25, 20]);
		expect(historyTrend(rows, 'sample')).toBeNull();
		expect(historyTrend(rows, 'prior')).toBeNull();
		expect(historyTrend([snapshot, { ...prior, row_count: null }], 'latest')).toBeNull();
	});
});

describe('profile measurements', () => {
	it('preserves exact decimal text and distinguishes zero, missing and tiny percentages', () => {
		expect(display('9007199254740993.0100')).toBe('9007199254740993.0100');
		expect(display(null)).toBe('—');
		expect(display(0)).toBe('0');
		expect(percent(0.001)).toBe('<0.01%');
		expect(percent(99.999)).toBe('>99.99%');
		expect(percent(0)).toBe('0%');
		expect(percent(null)).toBe('—');
	});
	it('keeps chart counts and bin endpoints exact without showing restricted values', () => {
		const column: ColumnProfile = {
			name: 'amount',
			column_id: 'amount-id',
			data_type: 'numeric',
			null_count: 0,
			blank_count: 0,
			non_null_count: 20,
			populated_count: 20,
			empty_count: null,
			whitespace_count: null,
			repeated_count: 0,
			missing_count: 0,
			missing_percentage: 0,
			distinct_count: 20,
			distinct_ratio: 1,
			unavailable: {},
			withheld: false,
			statistics: {
				numeric: {
					histogram: [
						{
							lower: '9007199254740993.01',
							upper: '9007199254740993.02',
							count: 20,
							upper_inclusive: true,
						},
					],
				},
			},
		};
		expect(distribution(column)?.data).toEqual([
			{ bucket: '[9007199254740993.01, 9007199254740993.02]', rows: 20 },
		]);
		expect(distribution({ ...column, withheld: true })).toBeNull();
		expect(distribution({ ...column, statistics: {} })).toBeNull();
		expect(
			distribution({ ...column, statistics: { category: { ranked_counts: [10, 10] } } })
				?.data,
		).toEqual([
			{ bucket: '1', rows: 10 },
			{ bucket: '2', rows: 10 },
		]);
	});
});

describe('review decisions', () => {
	const rule: Hypothesis = {
		id: 'h',
		run_id: 'r',
		profile_id: 'p',
		comparison_id: 'c',
		snapshot_at: snapshot.requested_at,
		kind: 'experiment',
		verdict: 'supported',
		origin: 'predefined',
		formula: { operation: 'sum', measure: 'received_qty' },
		limitation: null,
		tables: [],
		review_action: null,
		publication_status: null,
		current: true,
	};
	it('distinguishes the tested formulas', () => {
		expect(formula(rule)).toBe('Sum of received_qty');
		expect(formula({ ...rule, formula: { ...rule.formula, operation: 'latest' } })).toBe(
			'Latest received_qty',
		);
		expect(
			formula({ ...rule, formula: { operation: 'report_by_month', date: 'posting_date' } }),
		).toBe('Report by posting_date');
	});
	it('only permits approvals for a current, supported, undecided calculation', () => {
		expect(approvable(rule)).toBe(true);
		for (const patch of [
			{ current: false },
			{ review_action: 'approve' },
			{ review_action: 'request_evidence' },
		]) {
			expect(reviewable({ ...rule, ...patch })).toBe(false);
			expect(approvable({ ...rule, ...patch })).toBe(false);
		}
		for (const patch of [
			{ verdict: 'ambiguous' },
			{ verdict: 'insufficient_evidence' },
			{ verdict: 'contradicted' },
			{ kind: 'allocation' },
			{ formula: { operation: 'unknown' } },
		]) {
			expect(reviewable({ ...rule, ...patch })).toBe(true);
			expect(approvable({ ...rule, ...patch })).toBe(false);
		}
	});
});
