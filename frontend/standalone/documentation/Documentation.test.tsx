// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

// @vitest-environment jsdom

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { DocumentationItem } from '@/types/documentation';
import Documentation from './Documentation';

const requests = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), postBlob: vi.fn() }));
vi.mock('@/api/requests', () => ({ requests }));

const source = { name: 'Planning', enabled: true, include_examples: false, state: 'ready' };
const entry: DocumentationItem = {
	target_id: 'branch',
	table: 'Service',
	column: 'Station',
	kind: 'column',
	version: 'v1',
	original: 'An office.',
	text: 'A delivery stop.',
	basis: 'inferred',
	status: 'reviewed',
	issue: '',
	decision: null,
	protected: false,
	history: [],
	evidence: { rows: 83, missing_rows: 0 },
};
const rule: DocumentationItem = {
	...entry,
	original: '',
	kind: 'rule',
	target_id: 'hypothesis',
	column: 'Service.Fee',
	status: 'ambiguous',
	basis: 'observed',
	text: 'Two expressions agree.',
	evidence: { alternatives: [{ matched: 83, mismatched: 0 }] },
};
let items: DocumentationItem[];
let root: ReturnType<typeof createRoot>;
let cache: QueryClient;
const waitFor = async (text: string) => {
	for (let attempt = 0; attempt < 50 && !document.body.textContent?.includes(text); attempt++) {
		await act(async () => {
			await new Promise((resolve) => setTimeout(resolve, 5));
		});
	}
	expect(document.body.textContent).toContain(text);
};
const button = (label: string) =>
	Array.from(document.querySelectorAll('button')).find((b) => b.textContent === label);
const click = async (label: string) =>
	act(async () => {
		button(label)!.click();
	});
const input = async (selector: string, value: string) =>
	act(async () => {
		const element = document.querySelector(selector)!;
		const setter = Object.getOwnPropertyDescriptor(
			Object.getPrototypeOf(element),
			'value',
		)!.set!;
		setter.call(element, value);
		element.dispatchEvent(
			new Event(element instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }),
		);
	});
const render = async (admin = true) => {
	await act(async () => {
		root.render(
			<QueryClientProvider client={cache}>
				<Documentation admin={admin} />
			</QueryClientProvider>,
		);
	});
	await waitFor(items[0]?.text || 'No documentation yet');
};
beforeEach(() => {
	items = [entry];
	vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
	root = createRoot(document.body);
	cache = new QueryClient({ defaultOptions: { queries: { retry: false } } });
	requests.get.mockImplementation(async (path) => {
		if (path === 'documentation') return { sources: [source] };
		if (path === 'documentation/concepts') return { items: [] };
		if (path === 'documentation/dictionary')
			return { run: { status: 'complete', id: 'job' }, items };
		if (path === 'documentation/preflight')
			return { warnings: ['Some attributes cannot be projected.'] };
		throw Error('Unexpected request');
	});
	requests.post.mockResolvedValue({ saved: true });
});
afterEach(() => {
	act(() => root.unmount());
	cache.clear();
	vi.restoreAllMocks();
	vi.resetAllMocks();
	vi.unstubAllGlobals();
});

it('prioritizes unconfirmed rules, filters by name and searches both sides of the diff', async () => {
	items = [entry, rule];
	await render();
	expect(document.querySelector('article h2')?.textContent).toEqual('Service.Fee');
	expect(document.querySelector('article')?.textContent).toContain('Mismatched');
	expect(button('Acknowledge rule')).toBeUndefined();
	expect(button('Edit')).toBeUndefined();
	await input('input[type=search]', 'OFFICE');
	expect(document.querySelector('article h2')?.textContent).toBe('Service.Station');
	expect(document.querySelector('article')?.textContent).toContain('Missing rows');
	await input('select[aria-label="Filter entries"]', 'Business rules');
	expect(document.body.textContent).toContain('No entries match');
	await click('Clear filters');
	await click('Reject rule');
	expect(requests.post).not.toHaveBeenCalled();
	await click('Confirm rejection');
	await waitFor('Decision saved');
	expect(requests.post).toHaveBeenCalledWith('documentation/decision', {
		database_name: 'Planning',
		target_id: 'hypothesis',
		version: 'v1',
		action: 'reject',
	});
});

it('allows rule acknowledgment only after a snapshot match', async () => {
	items = [{ ...rule, status: 'snapshot_consistent' }];
	await render();
	expect(button('Edit')).toBeUndefined();
	await click('Acknowledge rule');
	await click('Confirm acknowledgment');
	await waitFor('Decision saved');
	expect(requests.post).toHaveBeenCalledWith(
		'documentation/decision',
		expect.objectContaining({ action: 'approve', target_id: rule.target_id }),
	);
});

it('saves an edit with its version and restores a previous definition through a new decision', async () => {
	items = [{ ...entry, status: 'unresolved' }];
	await render();
	expect(button('Approve')).toBeUndefined();
	await click('Edit');
	await input('textarea', '   ');
	expect(button('Save definition')!.disabled).toBe(true);
	await input('textarea', '  An arrival point.  ');
	await input('form input', 'Clarified scope');
	items = [
		{
			...entry,
			version: 'v2',
			decision: 'edit',
			text: 'An arrival point.',
			history: [{ actor: 'Manager', action: 'edit', reason: 'Clarified scope' }],
		},
	];
	await click('Save definition');
	await waitFor('Edited by Manager');
	expect(requests.post).toHaveBeenCalledWith('documentation/decision', {
		database_name: 'Planning',
		target_id: 'branch',
		version: 'v1',
		action: 'edit',
		text: 'An arrival point.',
		reason: 'Clarified scope',
	});
	await click('Restore previous definition');
	items = [{ ...entry, version: 'v3', decision: 'restore' }];
	await click('Confirm restore');
	await waitFor('Restored');
	expect(requests.post).toHaveBeenLastCalledWith('documentation/decision', {
		database_name: 'Planning',
		target_id: 'branch',
		version: 'v2',
		action: 'restore',
	});
});

it('refreshes after conflict without resubmitting the obsolete proposal', async () => {
	await render();
	await click('Approve');
	expect(requests.post).not.toHaveBeenCalled();
	requests.post.mockResolvedValue({ error: true, status: 409, message: 'Version changed' });
	items = [{ ...entry, version: 'v2', status: 'stale', protected: true }];
	await click('Confirm approval');
	await waitFor('Version changed');
	await waitFor('Stale evidence');
	expect(requests.post).toHaveBeenCalledTimes(1);
	expect(button('Approve')).toBeUndefined();
	expect(button('Edit')).toBeUndefined();
	expect(button('Reject')).toBeUndefined();
	expect(button('Refresh evidence')).toBeDefined();
});

it('does not allow replacement of protected definitions', async () => {
	items = [{ ...entry, protected: true }];
	await render();
	expect(button('Edit')).toBeUndefined();
	expect(button('Approve')).toBeUndefined();
	expect(button('Reject')).toBeDefined();
});

it('does not request administrative data or render edits and history for readers', async () => {
	items = [
		{
			...entry,
			decision: 'approve',
			history: [{ action: 'approve', actor: 'Internal actor' }],
		},
	];
	await render(false);
	expect(document.body.textContent).not.toContain(entry.original);
	expect(document.body.textContent).not.toContain('Internal actor');
	expect(button('Restore previous definition')).toBeUndefined();
	expect(button('Export')).toBeUndefined();
	expect(button('Refresh evidence')).toBeUndefined();
	expect(requests.get.mock.calls.map((c) => c[0])).toEqual([
		'documentation',
		'documentation/dictionary',
	]);
	expect(requests.get).toHaveBeenLastCalledWith('documentation/dictionary', {
		database_name: source.name,
	});
});

it('uses explicit example consent for a refresh and clears consent on disable', async () => {
	await render();
	await click('Refresh evidence');
	const checkbox = document.querySelector<HTMLInputElement>('input[type=checkbox]')!;
	expect(checkbox.checked).toBe(false);
	await act(async () => checkbox.click());
	await click('Refresh now');
	await waitFor('Documentation requested.');
	expect(requests.post).toHaveBeenCalledWith('documentation/refresh', {
		database_name: 'Planning',
		enabled: true,
		include_examples: true,
	});
	await click('Refresh evidence');
	await click('Disable documentation jobs');
	await waitFor('Documentation jobs disabled.');
	expect(requests.post).toHaveBeenLastCalledWith('documentation/refresh', {
		database_name: 'Planning',
		enabled: false,
		include_examples: false,
	});
});

it('shows export warnings before the user requests a sample-free archive', async () => {
	await render();
	await click('Export');
	await waitFor('Some attributes cannot be projected.');
	expect(requests.postBlob).not.toHaveBeenCalled();
	requests.postBlob.mockResolvedValue({ error: true, message: 'Export failed' });
	await click('Download Apache Ossie ZIP');
	await waitFor('Export failed');
	expect(requests.postBlob).toHaveBeenCalledWith('documentation/export', {
		database_name: 'Planning',
		format: 'ossie',
	});
});

it('discards an open confirmation when the database is changed', async () => {
	requests.get.mockImplementation(async (path, params) => {
		if (path === 'documentation')
			return { sources: [source, { ...source, name: 'Transport' }] };
		return {
			run: null,
			items: [
				{
					...entry,
					text: params.database_name === 'Planning' ? entry.text : 'A railway station.',
				},
			],
		};
	});
	await render();
	await click('Approve');
	await input('header select', 'Transport');
	await waitFor('A railway station.');
	expect(button('Confirm approval')).toBeUndefined();
	expect(requests.post).not.toHaveBeenCalled();
	await click('Approve');
	await click('Confirm approval');
	await waitFor('Decision saved.');
	expect(requests.post).toHaveBeenCalledWith(
		'documentation/decision',
		expect.objectContaining({ database_name: 'Transport', action: 'approve' }),
	);
});

it('drops cached content on access loss and never interprets evidence as markup', async () => {
	items = [{ ...entry, evidence: { T: { table: '<img src=x>', rows: 15 } } }];
	await render();
	expect(document.body.textContent).toContain('<img src=x>');
	expect(document.querySelector('img')).toBeNull();
	requests.get.mockImplementation(async (path) =>
		path === 'documentation'
			? { sources: [source] }
			: { error: true, message: 'Access changed', status: 403 },
	);
	await click('Reload');
	await waitFor('Access changed');
	expect(document.body.textContent).not.toContain(entry.text);
	expect(button('Export')).toBeUndefined();
	expect(button('Approve')).toBeUndefined();
});

it('blocks only affected destinations and binds downloads to the displayed revision', async () => {
	const original = requests.get.getMockImplementation()!;
	requests.get.mockImplementation(async (path, params) =>
		path === 'documentation/preflight'
			? {
					revision: 'scope-17',
					warnings: [],
					issues: [
						{
							severity: 'error',
							destination: 'ossie',
							objects: ['Blank'],
							reason: 'Missing key.',
							remedy: 'Use native YAML.',
						},
						{
							severity: 'warning',
							destination: 'cortex',
							objects: ['Notes'],
							reason: 'Limited annotations.',
							remedy: 'Keep the source file.',
						},
					],
				}
			: original(path, params),
	);
	await render();
	await click('Export');
	await waitFor('Blocked exports');
	expect(document.body.textContent).toContain('Keep the source file.');
	expect(button('Download Apache Ossie ZIP')?.disabled).toBe(true);
	expect(button('Download native YAML')?.disabled).toBe(false);
	requests.postBlob.mockResolvedValue({ error: true, message: 'Stale evidence', status: 409 });
	await click('Download native YAML');
	await waitFor('Stale evidence');
	expect(requests.postBlob).toHaveBeenCalledWith('documentation/export', {
		database_name: 'Planning',
		format: 'native',
		revision: 'scope-17',
	});
});
