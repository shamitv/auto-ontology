// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

// @vitest-environment jsdom

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { Models } from './Models';
import { key, path, type Masked, type Models as ModelSettings } from './useModels';

const requests = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock('@/api/requests', () => ({ requests }));
vi.mock('./Login', () => ({ field: '', action: '' }));
vi.mock('./Readiness', () => ({ Readiness: () => null }));

const inherited: Masked = {
	endpoint: 'https://api.deepseek.com/v1',
	model: 'deepseek-flash',
	enabled: false,
	thinking: 'disabled',
	managed: false,
	has_key: false,
};
const separate: Masked = {
	endpoint: 'https://reviewer.example.org/v1',
	model: 'checker',
	enabled: true,
	thinking: null,
	managed: false,
	has_key: true,
};
const settings = (revision: number, reviewer: Masked): ModelSettings => ({
	revision,
	roles: {
		reviewer,
		reasoning: { ...inherited, enabled: true, has_key: true },
		non_reasoning: inherited,
		embedding: { ...separate, model: 'embed' },
		rerank: { ...separate, enabled: false },
	},
});

let root: ReturnType<typeof createRoot>;
let cache: QueryClient;

beforeEach(() => {
	vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
	root = createRoot(document.body);
	cache = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
});

afterEach(() => {
	act(() => root.unmount());
	cache.clear();
	vi.resetAllMocks();
	vi.unstubAllGlobals();
});

const render = async (reviewer: Masked = inherited) => {
	cache.setQueryData(key, settings(4, reviewer));
	await act(async () => {
		root.render(
			<MemoryRouter>
				<QueryClientProvider client={cache}>
					<Models />
				</QueryClientProvider>
			</MemoryRouter>,
		);
	});
	return document.querySelector<HTMLFormElement>('form[aria-label="SQL reviewer"]')!;
};
const click = async (form: HTMLFormElement, name: string) => {
	const control = Array.from(form.querySelectorAll<HTMLElement>('label,button')).find(
		(el) => el.textContent?.trim() === name,
	)!;
	await act(async () => control.click());
	// React Query batches cache change notifications after the mutation settles.
	await act(async () => {
		await new Promise((resolve) => setTimeout(resolve, 0));
	});
};
const input = (form: HTMLFormElement, name: string) =>
	form.querySelector<HTMLInputElement>('input[name="' + name + '"]')!;
const fill = (form: HTMLFormElement, name: string, value: string) =>
	act(() => {
		const field = input(form, name);
		Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(
			field,
			value,
		);
		field.dispatchEvent(new Event('input', { bubbles: true }));
	});

it('shows the inherited model and privacy notice while keeping the reviewer enabled', async () => {
	const form = await render();
	expect(form.textContent).toContain('Generating model · deepseek-flash');
	expect(form.textContent).toContain('Thinking disabled');
	expect(form.textContent).toContain('approved relationships and column profiles');
	expect(form.textContent).toContain('raw result rows');
	expect(form.textContent).toContain('Always on');
	expect(form.textContent).not.toContain('Disabled. No ranking');
	expect(form.querySelector('button[value=test]')?.matches(':disabled')).toBe(true);
	await click(form, 'Use separate reviewer');
	expect(input(form, 'endpoint').value).toBe('');
	expect(input(form, 'model').value).toBe('');
	expect(input(form, 'api_key').placeholder).toBe('Keyless');
});

it('tests then saves an independent endpoint and resets to the generator without sending a key', async () => {
	const form = await render();
	await click(form, 'Use separate reviewer');
	fill(form, 'endpoint', separate.endpoint);
	fill(form, 'model', separate.model);
	fill(form, 'api_key', 'test-key');
	requests.post.mockResolvedValue({ dimensions: null });
	await click(form, 'Test');
	const payload = {
		role: 'reviewer',
		revision: 4,
		enabled: true,
		endpoint: separate.endpoint,
		model: separate.model,
		api_key: 'test-key',
	};
	expect(requests.post).toHaveBeenCalledWith(path + '/test', payload);
	expect(requests.put).not.toHaveBeenCalled();
	expect(form.textContent).toContain('Test passed.');
	requests.put.mockResolvedValueOnce(settings(5, separate));
	await click(form, 'Save');
	expect(requests.put).toHaveBeenCalledWith(path, payload);
	expect(form.textContent).toContain('Active reviewer · checker');
	expect(input(form, 'api_key').value).toBe('');
	expect(input(form, 'api_key').placeholder).toBe('Saved key');
	fill(form, 'api_key', 'discarded');
	await click(form, 'Use generating model');
	expect(form.textContent).toContain('removes the separate reviewer');
	requests.put.mockResolvedValueOnce(settings(6, inherited));
	await click(form, 'Save');
	expect(requests.put).toHaveBeenLastCalledWith(path, {
		role: 'reviewer',
		revision: 5,
		enabled: false,
	});
	expect(form.textContent).toContain('Generating model · deepseek-flash');
	expect(form.textContent).toContain('Settings saved.');
	await click(form, 'Use separate reviewer');
	expect(input(form, 'api_key').value).toBe('');
	expect(input(form, 'endpoint').value).toBe('');
	expect(input(form, 'model').value).toBe('');
});

it('keeps keys bound to their endpoint and sends DeepSeek thinking on explicit tests', async () => {
	const form = await render(separate);
	expect(input(form, 'api_key').placeholder).toBe('Saved key');
	fill(form, 'api_key', 'do-not-transfer');
	fill(form, 'endpoint', inherited.endpoint);
	expect(input(form, 'api_key').value).toBe('');
	expect(input(form, 'api_key').required).toBe(true);
	fill(form, 'model', inherited.model);
	fill(form, 'api_key', 'new-test-key');
	form.querySelector<HTMLSelectElement>('select[name=thinking]')!.value = 'disabled';
	requests.post.mockResolvedValue({ error: true, message: 'Reviewer probe failed' });
	await click(form, 'Test');
	expect(requests.post).toHaveBeenCalledWith(path + '/test', {
		role: 'reviewer',
		revision: 4,
		enabled: true,
		endpoint: inherited.endpoint,
		model: inherited.model,
		api_key: 'new-test-key',
		thinking: 'disabled',
	});
	expect(form.querySelector('[role=alert]')?.textContent).toContain('Reviewer probe failed');
	expect(form.textContent).toContain('Active reviewer · checker');
	expect(requests.put).not.toHaveBeenCalled();
});

it('shows the startup reviewer without controls that could change it', async () => {
	const form = await render({ ...separate, managed: true });
	expect(form.textContent).toContain('Managed at startup');
	expect(form.textContent).toContain('Active reviewer · checker');
	expect(input(form, 'endpoint').matches(':disabled')).toBe(true);
	expect(form.querySelector('button,input[type=radio]')).toBeNull();
});
