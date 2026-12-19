// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

// @vitest-environment jsdom

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { RelationshipReviews } from './RelationshipReviews';

const requests = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('@/api/requests', () => ({ requests }));

const candidate = {
	schema_name: 'main',
	table_name: 'Artist',
	column_name: 'ArtistId',
	attribute_id: 'artist',
	non_null: 347,
	matched: 347,
	joined: 347,
	distinct_values: 204,
	unique: true,
	reason: 'Several parents fit the evidence.',
	status: 'pending',
	can_approve: true,
};
const review = {
	child_id: 'album',
	schema_name: 'main',
	table_name: 'Album',
	column_name: 'ArtistId',
	version: 'initial',
	observed_at: '2026-10-01T10:00Z',
	history: [],
	candidates: [
		candidate,
		{
			...candidate,
			table_name: 'Other',
			attribute_id: 'other',
			matched: 275,
			joined: 275,
			can_approve: false,
		},
	],
};
const path = 'semantic-compilation/relationship-reviews';
let root: ReturnType<typeof createRoot>;
let cache: QueryClient;

const waitFor = async (text: string) => {
	await vi.waitFor(async () => {
		await act(async () => {
			await new Promise((resolve) => setTimeout(resolve, 0));
		});
		expect(document.body.textContent).toContain(text);
	});
};

beforeEach(async () => {
	vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
	root = createRoot(document.body);
	cache = new QueryClient({ defaultOptions: { queries: { retry: false } } });
	requests.get.mockResolvedValue([review]);
	await act(async () => {
		root.render(
			<QueryClientProvider client={cache}>
				<RelationshipReviews source="Music" />
			</QueryClientProvider>,
		);
	});
	await waitFor('2 pending');
	for (const summary of document.querySelectorAll('summary')) summary.click();
});
afterEach(() => {
	act(() => root.unmount());
	cache.clear();
	vi.resetAllMocks();
	vi.unstubAllGlobals();
});

const buttons = (label: string) =>
	Array.from(document.querySelectorAll('button')).filter((b) => b.textContent === label);
const click = async (label: string, index = 0) => act(async () => buttons(label)[index].click());

it('shows lost rows and asks for confirmation before submitting a specific choice', async () => {
	expect(requests.get).toHaveBeenCalledWith(path, { database_name: 'Music' });
	expect(document.body.textContent).toContain('main.Album.ArtistId');
	expect(document.body.textContent).toContain('main.Artist.ArtistId');
	expect(document.body.textContent).toContain('72');
	expect(buttons('Approve')[1].disabled).toBe(true);
	await click('Reject', 1);
	expect(requests.post).not.toHaveBeenCalled();
	requests.post.mockResolvedValue({ saved: true });
	requests.get.mockResolvedValue([
		{
			...review,
			version: 'next',
			candidates: [candidate, { ...review.candidates[1], status: 'rejected' }],
		},
	]);
	await click('Confirm rejection');
	await waitFor('1 pending');
	expect(requests.post).toHaveBeenCalledWith(path, {
		database_name: 'Music',
		child_id: 'album',
		version: 'initial',
		attribute_id: 'other',
		action: 'reject',
	});
	await click('Approve');
	await click('Confirm approval');
	expect(requests.post).toHaveBeenLastCalledWith(path, {
		database_name: 'Music',
		child_id: 'album',
		version: 'next',
		attribute_id: 'artist',
		action: 'approve',
	});
});

it('refreshes a stale comparison without retrying the decision', async () => {
	requests.post.mockResolvedValue({ error: true, status: 409, message: 'Evidence changed' });
	requests.get.mockResolvedValue([
		{
			...review,
			version: 'next',
			candidates: [{ ...candidate, non_null: 350, can_approve: false }],
		},
	]);
	await click('Approve');
	await click('Confirm approval');
	await waitFor('Evidence changed');
	await waitFor('347 / 350');
	expect(buttons('Approve')[0].disabled).toBe(true);
	expect(buttons('Confirm approval')).toHaveLength(0);
	expect(requests.post).toHaveBeenCalledTimes(1);
});
