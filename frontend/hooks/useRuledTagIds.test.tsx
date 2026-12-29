// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

// @vitest-environment jsdom

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { Role } from '@/enums/auth';
import { useRuledTagIds } from './useRuledTagIds';
import { notifyRulesChanged } from './useRulesChanged';

const session = { user: { id: 'viewer', role: Role.Viewer } };
const getAll = vi.fn(async () => ({ data: [{ tags: [{ id: 'automatic' }] }] }));
vi.mock('@/auth/auth-client', () => ({ useSession: () => ({ data: session }) }));
vi.mock('@/api/rules', () => ({ rulesApi: { getAll: () => getAll() } }));

const Indicator = () => <output>{useRuledTagIds().has('automatic') ? 'ruled' : 'plain'}</output>;

it('only loads and displays rule indicators for users with tag management permission', async () => {
	vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
	const container = document.createElement('div');
	const root = createRoot(container);
	try {
		await act(async () => root.render(<Indicator />));
		expect(getAll).not.toHaveBeenCalled();
		expect(container.textContent).toBe('plain');

		session.user = { id: 'owner', role: Role.Admin };
		await act(async () => root.render(<Indicator />));
		expect(getAll).toHaveBeenCalledTimes(1);
		expect(container.textContent).toBe('ruled');

		session.user = { id: 'viewer', role: Role.Viewer };
		await act(async () => root.render(<Indicator />));
		await act(async () => notifyRulesChanged());
		expect(getAll).toHaveBeenCalledTimes(1);
		expect(container.textContent).toBe('plain');
	} finally {
		await act(async () => root.unmount());
		vi.unstubAllGlobals();
	}
});
