// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

// The legacy deployment does not install a browser session policy.
let token: string | undefined;
let expired: (() => void) | undefined;

export function bindBrowserSession(csrf: string, onExpired: () => void) {
	token = csrf;
	expired = onExpired;
}
export const isStandalone = () => token !== undefined;
export function csrfFor(method: string) {
	return /^(GET|HEAD)$/i.test(method) ? undefined : token;
}
export function checkSession(status?: number) {
	if (status === 401) expired?.();
}
export async function apiFetch(input: RequestInfo, init?: RequestInit) {
	if (!token) return fetch(input, init);
	const request = new Request(input, init);
	const url = new URL(request.url);
	if (url.origin !== location.origin || !url.pathname.startsWith('/api/'))
		throw Error('Expected a local API request');
	const csrf = csrfFor(request.method);
	if (csrf) request.headers.set('X-CSRF-Token', csrf);
	const response = await fetch(request, { mode: 'same-origin', redirect: 'error' });
	checkSession(response.status);
	return response;
}
