// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { afterEach, describe, expect, it, vi } from 'vitest';
import { GET } from './route';
import { POST as preview } from './preview/route';
import { POST as review } from './reviews/route';
import { POST as publish } from './publications/route';
import { INTERNAL_USER_HEADER } from '@/lib/internalIdentity';

const resolveUser = vi.hoisted(() => vi.fn());
vi.mock('@/auth/resolve-user', () => ({ resolveUser }));

afterEach(() => {
	vi.unstubAllGlobals();
	vi.resetAllMocks();
});

describe('constraint gateway', () => {
	for (const [path, handler] of [
		['?table_id=orders', GET],
		['/preview', preview],
		['/reviews', review],
		['/publications', publish],
	] as const) {
		it('checks permissions and forwards only the signed-in identity for ' + path, async () => {
			const upstream = vi.fn().mockResolvedValue(Response.json({}));
			vi.stubGlobal('fetch', upstream);
			const url = '/api/profiling/constraints' + path;
			const method = handler === GET ? 'GET' : 'POST';
			const body = method === 'POST' ? JSON.stringify({ version: 'reviewed' }) : undefined;
			const request = new Request('https://example.test' + url, {
				method,
				body,
				headers: {
					[INTERNAL_USER_HEADER]: 'untrusted',
					'Content-Type': 'application/json',
				},
			});
			resolveUser.mockResolvedValue(null);
			expect((await handler(request)).status).toBe(401);
			resolveUser.mockResolvedValue({ id: 'reader', role: 'viewer' });
			if (method === 'POST') {
				expect((await handler(request)).status).toBe(403);
				resolveUser.mockResolvedValue({ id: 'author', role: 'admin' });
			}
			expect(upstream).not.toHaveBeenCalled();
			const result = await handler(request);
			expect(result.headers.get('cache-control')).toBe('private, no-store');
			expect(upstream).toHaveBeenCalledWith(
				expect.stringContaining(url),
				expect.objectContaining({
					method,
					body: body === undefined ? undefined : new TextEncoder().encode(body).buffer,
					headers: expect.objectContaining({
						'Content-Type': 'application/json',
						[INTERNAL_USER_HEADER]: method === 'GET' ? 'reader' : 'author',
					}),
				}),
			);
		});
	}
});
