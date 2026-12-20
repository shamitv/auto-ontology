// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

// @vitest-environment jsdom

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { Concept, ConceptText } from '@/types/concepts';
import { ConceptLinks, Concepts } from './Concepts';

const requests = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('@/api/requests', () => ({ requests }));
const source = { name: 'Depot', state: 'ready', enabled: true, include_examples: false };
const draft: ConceptText = {
	name: 'Usage amount',
	definition: 'Cost recorded per call.',
	grain: 'One call.',
	unit: 'unknown',
	links: [
		{
			schema: 'main',
			table: 'calls',
			column: 'fee',
			role: 'recorded_in',
			concept_id: null,
			via: null,
			focus: 'db|s|calls|fee',
		},
		{
			schema: 'main',
			table: 'rates',
			column: 'id',
			role: 'related_to',
			concept_id: null,
			via: 'tariff',
			focus: 'db|s|rates|id',
		},
	],
};
const entry: Concept = {
	id: 'x',
	version: 'v',
	published_version: 'p',
	published: { ...draft, definition: 'Current approved wording.' },
	proposed: draft,
	status: 'reviewed',
	evidence: { warnings: ['Check the currency.'] },
	history: [
		{
			version: 'prev',
			action: 'edit',
			actor: 'owner',
			at: '2026-01-01',
			reason: 'private',
			content: draft,
			restorable: true,
		},
	],
};
let root: ReturnType<typeof createRoot>;
let cache: QueryClient;
beforeEach(() => {
	vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
	cache = new QueryClient({ defaultOptions: { queries: { retry: false } } });
	root = createRoot(document.body);
	requests.get.mockResolvedValue({ items: [entry] });
	requests.post.mockResolvedValue({ saved: true });
});
afterEach(() => {
	act(() => root.unmount());
	cache.clear();
	vi.resetAllMocks();
	vi.unstubAllGlobals();
});
const render = async (admin = true, catalog = false) => {
	await act(async () =>
		root.render(
			<QueryClientProvider client={cache}>
				{catalog ? (
					<ConceptLinks databaseName="Depot" table="rates" />
				) : (
					<Concepts source={source} admin={admin} busy={false} />
				)}
			</QueryClientProvider>,
		),
	);
	if (!catalog) await act(async () => document.querySelector('summary')!.click());
	for (
		let i = 0;
		i < 40 && !document.body.textContent?.includes('Current approved wording.');
		i++
	) {
		await act(async () => {
			await new Promise((resolve) => setTimeout(resolve, 5));
		});
	}
	expect(document.body.textContent).toContain('Current approved wording.');
};
const click = async (label: string) =>
	act(async () => {
		Array.from(document.querySelectorAll('button'))
			.find((b) => b.textContent === label)!
			.click();
	});
it('compares versions, removes only a supporting link and sends both expected versions', async () => {
	await render();
	expect(document.body.textContent).toContain('Check the currency.');
	expect(document.querySelector('a')?.getAttribute('href')).toBe(
		'/data?focus=db%7Cs%7Ccalls%7Cfee',
	);
	await click('Edit concept');
	const [anchor, related] = document.querySelectorAll<HTMLInputElement>('input[type=checkbox]');
	expect(anchor.disabled).toBe(true);
	await act(async () => related.click());
	expect(document.querySelector('.line-through')?.textContent).toContain('rates');
	await click('Approve changes');
	expect(requests.post).toHaveBeenCalledWith(
		'documentation/concepts/decision',
		expect.objectContaining({
			action: 'edit',
			id: 'x',
			version: 'v',
			published_version: 'p',
			keep_links: [0],
		}),
	);
});
it('chooses a specific approved revision for restoration', async () => {
	await render();
	await click('Restore this revision');
	await click('Confirm restore');
	expect(requests.post).toHaveBeenCalledWith(
		'documentation/concepts/decision',
		expect.objectContaining({ action: 'restore', restore_version: 'prev' }),
	);
});
it.each([true, false])(
	'restricts reader content to published claims, catalog %s',
	async (catalog) => {
		requests.get.mockResolvedValue({ items: [{ id: entry.id, published: entry.published }] });
		await render(false, catalog);
		expect(document.body.textContent).not.toContain('private');
		expect(document.body.textContent).not.toContain('Check the currency.');
		expect(document.body.textContent).not.toContain('Edit concept');
	},
);
