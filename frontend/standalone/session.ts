// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { requests } from '@/api/requests';
import { bindBrowserSession } from '@/api/browserSession';
import type { User } from '@/types/auth';

export type Session = {
	user: User & { birthday: string | null };
	csrf_token: string;
	permissions: string[];
	features: { custom_analysis_enabled: boolean; visualization_enabled: boolean };
};
let current: Session | null = null;
export const useSession = () => ({ data: current, isPending: false });

export const userCan = (user: { id: string }, grants: Record<string, string[]>) =>
	current?.user.id === user.id &&
	Object.entries(grants).every(([resource, actions]) =>
		actions.every((action) => current?.permissions.includes(resource + ':' + action)),
	);

// The cookie is shared by tabs, but the graph and React Query caches are per document.
const changes =
	typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel('py-ontology-session');
function clearAccountCache() {
	current = null;
	try {
		localStorage.removeItem('auto_ontology.dataTree.openState');
		localStorage.removeItem('ao-chat-seen');
		for (const name of Object.keys(sessionStorage)) {
			if (name.startsWith('profiling.run.')) sessionStorage.removeItem(name);
		}
	} catch {
		// Storage may be blocked by browser privacy settings.
	}
}
changes?.addEventListener('message', () => {
	clearAccountCache();
	location.reload();
});
window.addEventListener('pageshow', (event) => {
	if (event.persisted) location.reload();
});
export function announceChange() {
	clearAccountCache();
	changes?.postMessage('changed');
}

export function endSession() {
	announceChange();
	// A fresh document drops graph and chat module state, in-flight streams and query caches.
	window.location.replace('/login');
}
export async function signOut() {
	const res = await requests.post('auth/sign-out');
	if (!res.error) endSession();
	else throw Error(res.message);
}
export async function loadSession() {
	const res = await requests.get<Session>('auth/session');
	if (res.error) {
		if (res.status === 401) return null;
		throw Error(res.message);
	}
	current = res;
	bindBrowserSession(res.csrf_token, endSession);
	return res;
}
export const authClient = {
	updateUser: async (input: { name: string; image: string | null; birthday: string }) => {
		const res = await requests.patch('auth/profile', {
			...input,
			birthday: input.birthday || null,
		});
		if (res.error) return { error: { message: res.message } };
		location.reload();
		return { error: null };
	},
};
