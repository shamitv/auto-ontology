// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

// @vitest-environment jsdom

import { act, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, expect, it, vi } from 'vitest';
import { streamChat } from '@/api/chat';
import { toMessage } from '@/api/conversations';
import { AnswerDetails } from '@/components/chatPage/AnswerDetails';
import {
	BreadcrumbProvider,
	useBreadcrumbs,
	useBreadcrumbTrail,
} from '@/contexts/BreadcrumbContext';
import { resolveSource, sourcesOf } from '@/lib/sqlSources';
import { useChat } from '@/lib/useChat';
import { useSearchParams } from './navigation';

const requests = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('@/api/requests', () => ({ requests }));
vi.mock('@/api/chat', () => ({ streamChat: vi.fn() }));
vi.mock('next/navigation', () => import('./navigation'));
vi.mock('@/common/Tag', () => ({ Tag: () => null }));
vi.mock('@/common/Button', () => ({ Button: () => null, CopyButton: () => null }));
vi.mock('@/common/Hint', () => ({ Hint: ({ children }: { children: ReactNode }) => children }));
vi.mock('@/common/modal', () => ({ Modal: () => null }));
vi.mock('@/common/icons', () => ({ Icon: () => null, IconName: {} }));

const sql = 'SELECT * FROM main.Orders';
const table = (database: string, schema = 'main', name = 'Orders') => ({
	id: database + '-table',
	type: 'Table',
	name,
	breadcrumbs: [
		{ type: 'Database', name: database, id: database + '-db' },
		{ type: 'Schema', name: schema, id: database + '-schema' },
	],
});

afterEach(() => {
	vi.resetAllMocks();
	vi.unstubAllGlobals();
});

it('only opens an unscoped or schema-qualified source if its catalog path is unambiguous', async () => {
	requests.post.mockResolvedValue({ data: [table('A'), table('B')] });
	expect((await resolveSource(sourcesOf(sql)[0])).href).toBe('/data');
	expect((await resolveSource(sourcesOf(sql, 'missing')[0])).href).toBe('/data');
	requests.post.mockResolvedValue({ data: [table('A', 'other'), table('B')] });
	expect((await resolveSource(sourcesOf(sql, 'A')[0])).href).toBe('/data');
	expect((await resolveSource(sourcesOf(sql)[0])).href).toBe(
		'/data?focus=B-db%7CB-schema%7CB-table',
	);
});

it('looks up the entire quoted table name, excluding a CTE alias', async () => {
	const sources = sourcesOf('WITH x AS (SELECT * FROM "main"."orders.v2") SELECT * FROM x', 'B');
	expect(sources).toHaveLength(1);
	requests.post.mockResolvedValue({ data: [table('B', 'main', 'orders.v2')] });
	expect((await resolveSource(sources[0])).href).toBe('/data?focus=B-db%7CB-schema%7CB-table');
	expect(requests.post).toHaveBeenCalledWith(
		'search/global-search',
		expect.objectContaining({ search_term: 'orders.v2' }),
		undefined,
	);
});

const Trail = () => {
	const { items } = useBreadcrumbs();
	const focus = useSearchParams().get('focus');
	return (
		<output>
			{items.map((item) => item.label).join(' » ')}
			{focus}
		</output>
	);
};

const Chat = () => {
	const { messages, sendMessage } = useChat();
	useBreadcrumbTrail([{ label: 'Orders' }]);
	const history = toMessage({
		id: '1',
		conversation_id: 'chat',
		role: 'assistant',
		content: 'Previous',
		sql_code: sql,
		target_db: 'A',
		sql_response: null,
		created_at: '2026-06-01T00:00Z',
	});
	return (
		<>
			<button id="ask" onClick={() => void sendMessage('Next', 'chat')}>
				Ask
			</button>
			<AnswerDetails message={messages.at(-1) ?? history} questionNumber={1} />
		</>
	);
};

it('opens identical SQL in the database of each answer and resets the chat trail on navigation', async () => {
	vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
	requests.post.mockResolvedValue({ data: [table('A'), table('B')] });
	vi.mocked(streamChat).mockImplementation((_, callbacks) => {
		callbacks.onStart?.();
		callbacks.onResult({
			type: 'result',
			target_db: 'B',
			answer: { response: 'Next', sql_code: sql },
		});
		return new AbortController();
	});
	const root = createRoot(document.body);
	const cache = new QueryClient();
	const waitForSource = async (path: string) =>
		vi.waitFor(async () => {
			await act(async () => {
				await new Promise((resolve) => setTimeout(resolve, 0));
			});
			expect(document.querySelector('aside')?.textContent).toContain(path);
		});
	try {
		await act(async () =>
			root.render(
				<QueryClientProvider client={cache}>
					<MemoryRouter initialEntries={['/chat']}>
						<BreadcrumbProvider>
							<Trail />
							<Routes>
								<Route path="/chat" element={<Chat />} />
								<Route path="/data" element={null} />
							</Routes>
						</BreadcrumbProvider>
					</MemoryRouter>
				</QueryClientProvider>,
			),
		);
		await waitForSource('A » main');
		expect(document.querySelector('output')?.textContent).toBe('Chat » Orders');
		await act(async () => document.getElementById('ask')!.click());
		await waitForSource('B » main');
		await act(async () =>
			document
				.querySelector<HTMLButtonElement>('[aria-label="Open main.Orders in Data"]')!
				.click(),
		);
		expect(document.querySelector('output')?.textContent).toBe('DataB-db|B-schema|B-table');
	} finally {
		act(() => root.unmount());
		cache.clear();
	}
});
