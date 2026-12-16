// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

// @vitest-environment jsdom

import { act, type ComponentProps } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ConstraintCandidate, ConstraintView, Finding } from '@/types/profiling';
import { Constraints } from './Constraints';

const api = vi.hoisted(() => ({
	constraints: vi.fn(),
	relationships: vi.fn(),
	previewConstraint: vi.fn(),
	reviewConstraint: vi.fn(),
	publishConstraint: vi.fn(),
}));
vi.mock('@/api/profiling', () => ({ profilingApi: api }));
vi.mock('next/link', () => ({
	default: ({ href, children }: ComponentProps<'a'>) => <a href={href}>{children}</a>,
}));
vi.mock('@/common/Button', () => import('../../common/Button/Button'));
vi.mock('@/enums/button', () => import('../../enums/button'));
vi.mock('@/common/modal', () => ({
	ConfirmModal: ({ onConfirm }: { onConfirm: () => void }) => (
		<button onClick={onConfirm}>Confirm</button>
	),
}));
vi.mock('@/common/Skeleton', () => ({ SkeletonCard: () => null }));

const term = { id: 'term', name: 'Order value' };
const candidate: ConstraintCandidate = {
	comparison_id: 'join',
	profile_id: 'scan',
	parent: { id: 'parent', name: 'orders' },
	child: { id: 'child', name: 'shipments' },
	parent_keys: ['order_id', 'line'],
	child_keys: ['order_id', 'line_no'],
	cardinality: 'one_to_many',
	measures: [{ id: 'm', name: 'amount', terms: [term] }],
	columns: [
		{ id: 'u', name: 'currency' },
		{ id: 'i', name: 'issuer' },
		{ id: 'd', name: 'posted' },
	],
};
const finding: Finding = {
	id: 'join',
	profile_id: 'scan',
	run_id: 'run',
	status: 'succeeded',
	kind: 'relationship',
	snapshot_at: '2026-10-01T15:00:00Z',
	failure_category: null,
	tables: [candidate.child, candidate.parent],
	observations: { left_table: 'shipments', right_table: 'orders', joined_rows: 42 },
};
const version: ConstraintView = {
	id: 'v',
	version: 'approved-version',
	comparison_id: 'join',
	profile_id: 'scan',
	term,
	status: 'approved',
	reason: null,
	updated_at: '2026-10-02T15:00:00Z',
	history: [
		{
			action: 'approve',
			at: '2026-10-02T15:00:00Z',
			actor: 'private-name',
			rationale: 'private-notes',
		},
	],
	rule: {
		id: 'v',
		version: 'approved-version',
		parent_schema: 'sales',
		parent_table: 'orders',
		parent_keys: candidate.parent_keys,
		child_schema: 'sales',
		child_table: 'shipments',
		child_keys: candidate.child_keys,
		cardinality: 'one_to_many',
		measure: 'amount',
		unit: 'USD',
		aggregations: ['sum'],
		population: 'all_parents',
		join_policy: 'preaggregate',
		blocked: false,
		issuer_column: 'issuer',
		issuer_value: 'private-issuer',
		unit_column: 'currency',
		date_column: 'posted',
		valid_from: '2026-01-01',
		valid_until: null,
		event_column: null,
		start_column: null,
		end_column: null,
	},
};

let root: ReturnType<typeof createRoot>;
let client: QueryClient;
beforeEach(() => {
	vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
	root = createRoot(document.body);
	client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
	api.constraints.mockResolvedValue({
		enabled: true,
		candidates: [candidate],
		constraints: [version],
	});
	api.relationships.mockResolvedValue([finding]);
});
afterEach(() => {
	act(() => root.unmount());
	client.clear();
	vi.unstubAllGlobals();
	vi.resetAllMocks();
});

const render = async (props: Partial<ComponentProps<typeof Constraints>> = {}) =>
	act(async () => {
		root.render(
			<QueryClientProvider client={client}>
				<Constraints
					tableId="parent"
					tablePath="/data?focus=orders"
					owner="account"
					profileId="scan"
					effective={[]}
					review={false}
					canReview
					canPublish
					{...props}
				/>
			</QueryClientProvider>,
		);
	});

const button = (text: string) =>
	Array.from(document.querySelectorAll('button')).find((button) => button.textContent === text)!;
const click = async (text: string) =>
	act(async () => {
		button(text).click();
	});
const input = (name: string) =>
	Array.from(document.querySelectorAll('label')).find((el) =>
		Array.from(el.childNodes).some(
			(node) => node.nodeType === Node.TEXT_NODE && node.textContent?.trim() === name,
		),
	)!.control as HTMLInputElement;
const change = (name: string, value: string) => {
	const field = input(name);
	act(() => {
		Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value')!.set!.call(
			field,
			value,
		);
		field.dispatchEvent(
			new Event(field.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }),
		);
	});
};
const waitFor = async (text: string) => {
	await vi.waitFor(async () => {
		await act(async () => {
			await new Promise((resolve) => setTimeout(resolve, 0));
		});
		expect(document.body.textContent).toContain(text);
	});
};

describe('SQL constraints', () => {
	it('binds a preview to the selected evidence, term, aggregation and optional filters before recording a decision', async () => {
		api.previewConstraint.mockResolvedValue({ version: version.version, rule: version.rule });
		api.reviewConstraint.mockResolvedValue(version);
		await render();
		await waitFor('Review a SQL constraint');
		await click('Review a SQL constraint');
		expect(button('Preview constraint').disabled).toBe(true);
		expect(document.body.textContent).not.toContain('Allow a direct');
		change('Parent measure', 'm');
		change('Linked term', 'term');
		change('Unit', 'USD');
		act(() => input('SUM').click());
		change('Issuer column (optional)', 'i');
		change('Issuer value', 'private-issuer');
		change('Date column (optional)', 'd');
		expect(button('Preview constraint').disabled).toBe(true);
		change('Valid from (inclusive)', '2026-01-01');
		change('Valid until (exclusive)', '2026-01-01');
		expect(button('Preview constraint').disabled).toBe(true);
		change('Valid until (exclusive)', '');
		await click('Preview constraint');
		await waitFor('Constraint preview');
		const draft = api.previewConstraint.mock.calls[0][0];
		expect(draft).toEqual({
			comparison_id: 'join',
			term_id: 'term',
			measure_id: 'm',
			aggregations: ['sum'],
			unit: 'USD',
			join_policy: 'preaggregate',
			population: 'all_parents',
			unit_column_id: 'u',
			issuer_column_id: 'i',
			issuer_value: 'private-issuer',
			date_column_id: 'd',
			valid_from: '2026-01-01',
			valid_until: null,
		});
		expect(input('Unit').matches(':disabled')).toBe(true);
		change('Decision', 'approve');
		change('Rationale', 'Verified units');
		await click('Record decision');
		expect(api.reviewConstraint).not.toHaveBeenCalled();
		await click('Confirm');
		await waitFor('Review another version');
		expect(api.reviewConstraint.mock.calls[0][0]).toEqual({
			action: 'approve',
			version: version.version,
			draft,
			rationale: 'Verified units',
		});
		expect(api.publishConstraint).not.toHaveBeenCalled();
	});
	it('requires separate versioned publication actions and keeps enforcement independent', async () => {
		let current = version;
		api.constraints.mockImplementation(async () => ({
			enabled: false,
			candidates: [],
			constraints: [current],
		}));
		await render({ review: true });
		await waitFor('Enforcement is off');
		for (const [action, status] of [
			['Stage', 'staged'],
			['Verify', 'verified'],
			['Activate', 'active'],
			['Withdraw', 'withdrawn'],
		] as const) {
			await click(action);
			current = { ...version, status };
			api.publishConstraint.mockResolvedValue(current);
			await click('Confirm');
			await waitFor(status[0].toUpperCase() + status.slice(1));
			expect(api.publishConstraint.mock.calls.at(-1)![0]).toEqual({
				id: version.id,
				version: version.version,
				action: action.toLowerCase(),
			});
		}
		expect(button('Withdraw')).toBeUndefined();
		expect(document.body.textContent).toContain('Enforcement is off');
	});
	it('shows reviewers why a version was suspended even after the snapshot changed', async () => {
		const suspended = {
			...version,
			status: 'suspended',
			reason: 'key_uniqueness_changed',
			rule: { ...version.rule, blocked: true },
		};
		api.constraints.mockResolvedValue({
			enabled: true,
			candidates: [candidate],
			constraints: [suspended],
		});
		await render({ profileId: 'later' });
		await waitFor('Suspended');
		for (const text of [
			'Key uniqueness changed',
			'blocked',
			'sales.orders.amount',
			'order_id, line_no',
			'Aggregate child rows',
			'approved-version',
		])
			expect(document.body.textContent).toContain(text);
		expect(document.querySelector('a')!.href).toContain('run_id=scan#finding-join');
		expect(document.body.textContent).toContain('private-notes');
		expect(button('Activate')).toBeUndefined();
	});
	it('limits readers to active versions, hiding private data and review actions', async () => {
		api.constraints.mockResolvedValue({
			enabled: true,
			candidates: [candidate],
			constraints: [version, { ...version, id: 'active', status: 'active' }],
		});
		await render({ canReview: false, canPublish: false });
		await waitFor('Active');
		expect(document.body.textContent).not.toMatch(
			/private-|Approved|Review a SQL constraint|Withdraw/,
		);
	});
	it('rejects a candidate from another snapshot or withheld evidence, and includes effective-date comparisons', async () => {
		const hidden = { ...finding, observations: { withheld: true } };
		const dated = { ...finding, id: 'effective', kind: 'effective' };
		api.relationships.mockResolvedValue([hidden, { ...finding, id: 'older' }]);
		api.constraints.mockResolvedValue({
			enabled: true,
			constraints: [],
			candidates: [
				candidate,
				{ ...candidate, comparison_id: 'older', profile_id: 'other' },
				{ ...candidate, comparison_id: 'effective' },
			],
		});
		await render({ review: true, effective: [dated] });
		await waitFor('Effective dates');
		expect(document.body.textContent).not.toContain('Join impact');
		expect(button('Review a SQL constraint')).toBeDefined();
	});
});
