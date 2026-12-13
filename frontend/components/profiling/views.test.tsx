// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import type { ComponentProps } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import type { Table } from '@/types/datasources';
import type { Evidence, Finding, HistoryEntry, TableProfile } from '@/types/profiling';
import { DiscoveryDashboard } from './DiscoveryDashboard';
import { views, type View } from './presentation';

// Render with the application's role grants, real charts and a seeded, offline query cache.
const search = new URLSearchParams();
vi.mock('next/navigation', () => ({ useRouter: () => ({}), useSearchParams: () => search }));
vi.mock('next/link', () => ({
	default: ({ href, children }: ComponentProps<'a'>) => <a href={href}>{children}</a>,
}));
vi.mock('@/auth/permissions', () => import('../../auth/permissions'));
vi.mock('@/auth/auth-access', () => import('../../auth/auth-access'));
vi.mock('@/enums/auth', () => import('../../enums/auth'));
vi.mock('@/api/profiling', () => ({ profilingApi: {} }));
vi.mock('@/components/profiling/ProfilingActions', () => ({ ProfilingActions: () => null }));
vi.mock('@/components/ResultChart', () => import('../ResultChart/ResultChart'));
vi.mock('@/components/chatPage/DynamicTable', () => ({ DynamicTable: () => null }));
vi.mock('@/adapters/ui/icons', () => ({ ChevronDown: () => null, Download: () => null }));
vi.mock('@/common/icons', () => ({ Icon: () => null, IconName: {} }));
vi.mock('@/common/modal', () => ({ ConfirmModal: () => null }));
vi.mock('@/common/Skeleton', () => ({ SkeletonCard: () => null }));
vi.mock('@/common/Button', () => import('../../common/Button/Button'));
vi.mock('@/enums/button', () => import('../../enums/button'));

const table: Table = {
	id: 't',
	name: 'orders',
	database_name: 'db',
	schema_name: 'schema',
	table_type: null,
	columns: [],
	columns_count: 1,
};
const scan: HistoryEntry = {
	run_id: 's',
	mode: 'full',
	status: 'succeeded',
	row_count: 462,
	metric_version: 3,
	requested_at: '2026-03-10T04:00:00Z',
	snapshot_at: '2026-03-10T04:13:00Z',
	duplicate_row_count: 0,
	duplicate_unavailable_reason: null,
	failure_category: null,
	changes: { previous_run_id: 'p', row_count_delta: 2, columns: [] },
};
const latest = {
	...scan,
	run_id: 'cancelled',
	status: 'cancelled',
	snapshot_at: null,
	requested_at: '2026-03-11T03:00:00Z',
	changes: null,
	row_count: null,
};
const earlier = {
	...scan,
	run_id: 'p',
	snapshot_at: '2026-03-09T04:13:00Z',
	row_count: 460,
	changes: null,
};
const profile: TableProfile = {
	table_id: table.id,
	table_name: table.name,
	profile: scan,
	latest_attempt: latest,
	segments: [],
	findings: [],
	columns: [
		{
			name: 'amount',
			column_id: 'c',
			data_type: 'numeric',
			non_null_count: 415,
			null_count: 47,
			blank_count: 0,
			missing_count: 47,
			empty_count: null,
			whitespace_count: null,
			populated_count: 415,
			repeated_count: 0,
			missing_percentage: 10.17,
			distinct_count: 415,
			distinct_ratio: 1,
			unavailable: {},
			withheld: false,
			statistics: {
				numeric: {
					median: '9007199254740993.01',
					histogram: [{ lower: '1', upper: '2', upper_inclusive: true, count: 415 }],
				},
			},
		},
	],
};
const join: Finding = {
	id: 'j',
	kind: 'relationship',
	run_id: 'd',
	profile_id: scan.run_id,
	snapshot_at: scan.snapshot_at,
	status: 'succeeded',
	tables: [],
	failure_category: null,
	observations: {
		left_table: 'orders',
		left_keys: ['region', 'order_id'],
		left_measure: 'amount',
		left_unit: 'USD',
		right_table: 'lines',
		right_keys: ['region', 'parent_id'],
		left: { orphan: 9, amounts: { original: '5100.40', lost: '150.75' } },
	},
};
const rule: Evidence = {
	id: 'h',
	comparison_id: 'c',
	run_id: 'd',
	profile_id: scan.run_id,
	snapshot_at: scan.requested_at,
	kind: 'experiment',
	verdict: 'supported',
	origin: 'predefined',
	formula: { operation: 'sum', measure: 'amount' },
	limitation: null,
	tables: [],
	review_action: null,
	publication_status: null,
	current: true,
	version: 'a'.repeat(64),
	evidence: { agreement_controls: 21 },
	alternatives: [],
	reviews: [],
	terms: [{ id: 'term', name: 'Revenue' }],
	definitions: [],
};

const render = (view: View, data = profile, role = 'viewer', evidence = rule) => {
	search.set('profile', view);
	const client = new QueryClient();
	const user = { id: 'person', role };
	const base = ['profiling', JSON.stringify([user.id, user.role]), table.id];
	client.setQueryData([...base, 'profile', undefined], data);
	client.setQueryData(
		[...base, 'history', data.latest_attempt?.status, data.latest_attempt?.run_id],
		data.profile ? [latest, scan, earlier] : [],
	);
	client.setQueryData([...base, 'relationships', scan.run_id], [join]);
	const rules = [...base, 'rules', scan.run_id];
	client.setQueryData(rules, [evidence]);
	client.setQueryData([...rules, 'evidence', evidence.id], evidence);
	const markup = renderToStaticMarkup(
		<QueryClientProvider client={client}>
			<DiscoveryDashboard table={table} tablePath="/data?focus=db%7Cs%7Ct" user={user} />
		</QueryClientProvider>,
	);
	client.clear();
	return markup;
};

describe('table discovery', () => {
	it('retains the successful timestamp alongside an interrupted refresh in all six views', () => {
		for (const view of Object.keys(views) as View[]) {
			const page = render(view);
			expect(page).toContain('10 Mar 2026, 04:13:00 UTC');
			expect(page).toContain('11 Mar 2026, 03:00:00 UTC');
			expect(page).toContain('Cancelled');
		}
	});
	it('provides chart data controls and focusable measurement tables', () => {
		for (const view of ['overview', 'quality', 'history'] as const) {
			const page = render(view);
			expect(page).toMatch(/<button [^>]*aria-expanded="false"[^>]*>Show data<\/button>/);
			expect(page).toMatch(/role="region" aria-label="[^"]+" tabindex="0"/i);
		}
		expect(render('overview')).toContain('9007199254740993.01');
		expect(render('history')).toContain('run_id=p');
	});
	it('withholds measurements from both chart and table even if stale counts remain', () => {
		const restricted = { ...profile, columns: [{ ...profile.columns[0], withheld: true }] };
		for (const view of ['overview', 'quality'] as const) {
			const page = render(view, restricted);
			expect(page).toContain('Restricted');
			expect(page).not.toContain('9007199254740993.01');
			expect(page).not.toContain('415');
			expect(page).not.toContain('Show data');
		}
	});
	it('shows ordered keys and precise monetary effects by direction', () => {
		const page = render('relationships');
		for (const v of ['region · order_id', 'region · parent_id', 'USD', '5100.40', '150.75'])
			expect(page).toContain(v);
	});
	it('separates absent, unsupported, sampled and restricted access', () => {
		const empty = { ...profile, profile: null, latest_attempt: null, columns: [] };
		expect(render('overview', empty)).toContain('No successful profile');
		expect(
			render('overview', { ...empty, unavailable_reason: 'unsupported_source' }),
		).toContain('PostgreSQL');
		expect(render('rules', { ...profile, profile: { ...scan, mode: 'sampled' } })).toContain(
			'Discovery requires a full',
		);
		expect(render('overview', profile, 'unknown')).toContain('unavailable for your account');
	});
	it('limits decisions to reviewers of current evidence and keeps the rules view read-only', () => {
		expect(render('rules', profile, 'admin')).not.toContain('Record a decision');
		const viewer = render('review');
		expect(viewer).toContain('Agreement controls');
		expect(viewer).not.toContain('Record a decision');
		expect(render('review', profile, 'admin')).toContain('Approve definition');
		expect(render('review', profile, 'admin', { ...rule, current: false })).not.toContain(
			'Record a decision',
		);
		expect(render('review', profile, 'admin', { ...rule, verdict: 'ambiguous' })).not.toContain(
			'Approve definition',
		);
	});
	it('keeps review notes private while showing the publication state', () => {
		const approved = {
			...rule,
			review_action: 'approve',
			publication_status: 'verified',
			reviews: [
				{
					reviewer: 'private-name',
					action: 'approve',
					reviewed_at: scan.requested_at,
					rationale: 'private-reason',
				},
			],
		};
		const viewer = render('rules', profile, 'viewer', approved);
		expect(viewer).toContain('Verified');
		expect(viewer).not.toContain('private-');
		expect(render('rules', profile, 'admin', approved)).toContain('private-reason');
	});
});
