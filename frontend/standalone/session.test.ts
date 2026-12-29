// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

// @vitest-environment jsdom

import { afterEach, expect, it, vi } from 'vitest';
import { readSeen, writeSeen } from '@/lib/chatSeen';
import { THEME_STORAGE_KEY } from '@/lib/theme';

afterEach(() => {
	vi.unstubAllGlobals();
	localStorage.clear();
	sessionStorage.clear();
});

it('clears conversation read times and account caches on session changes but keeps preferences', async () => {
	vi.stubGlobal('BroadcastChannel', undefined);
	const { announceChange } = await import('./session');
	const seen = { 'private-chat-id': 1780272000000 };
	writeSeen(seen);
	expect(readSeen()).toEqual(seen);
	localStorage.setItem(THEME_STORAGE_KEY, 'dark');
	localStorage.setItem('auto_ontology.dataTree.openState', 'private-db');
	sessionStorage.setItem('profiling.run.private-db', 'run-id');

	announceChange();

	expect(readSeen()).toEqual({});
	expect(localStorage.getItem('auto_ontology.dataTree.openState')).toBeNull();
	expect(sessionStorage.getItem('profiling.run.private-db')).toBeNull();
	expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
});
