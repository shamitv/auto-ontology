// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createInterface } from 'node:readline';
import { chromium } from '@playwright/test';

const python = resolve(process.argv[2]);
const fixture = fileURLToPath(new URL('../../dev_tools/check_browser.py', import.meta.url));
const child = spawn(python, ['-I', fixture], {
	cwd: dirname(python),
	env: {
		PATH: dirname(python),
		HOME: process.env.HOME,
		SystemRoot: process.env.SystemRoot,
		USERPROFILE: process.env.USERPROFILE,
		LOCALAPPDATA: process.env.LOCALAPPDATA,
		TEMP: process.env.TEMP,
		TMP: process.env.TMP,
	},
	stdio: ['pipe', 'pipe', 'inherit'],
});
const closed = once(child, 'exit');
const browser = await chromium.launch({ args: ['--enable-unsafe-swiftshader'] });
try {
	const lines = createInterface({ input: child.stdout });
	const [line] = await Promise.race([
		once(lines, 'line'),
		closed.then(() => {
			throw Error('Fixture stopped before startup');
		}),
	]);
	const { url, password, source, endpoint } = JSON.parse(line);
	const context = await browser.newContext({
		baseURL: url,
		viewport: { width: 1440, height: 950 },
	});
	const page = await context.newPage();
	const errors = [];
	context.setDefaultTimeout(8000);
	page.on('pageerror', (e) => {
		errors.push(e.message);
		console.error(e.message.slice(0, 150));
	});
	context.on('request', (r) => {
		if (new URL(r.url()).origin !== url && r.url().startsWith('http'))
			errors.push('Off-origin request');
	});
	context.on('response', (r) => {
		if (r.status() >= 400 && r.status() !== 401)
			errors.push(String(r.status()) + ' ' + new URL(r.url()).pathname);
	});
	const entry = await page.goto('/');
	assert.equal(entry?.status(), 200);
	// Cold browser startup on a shared runner can outlast a normal interaction.
	await page.getByLabel('Email').fill('owner@example.org', { timeout: 30000 });
	await page.getByLabel('Password').fill(password);
	await page.getByRole('button', { name: 'Sign in' }).click();
	await page.getByText('Model settings', { exact: true }).waitFor();
	const button = (name) => page.getByRole('button', { name, exact: true });
	const settings = page.getByRole('form', { name: 'Embeddings' });
	await settings.getByLabel('Endpoint URL').fill(endpoint);
	await settings.getByLabel('Model ID').fill('fixture');
	await settings.getByRole('button', { name: 'Test' }).click();
	await settings.getByText(/3 dimensions/).waitFor();
	await settings.getByRole('button', { name: 'Save' }).click();
	await settings.getByText('Settings saved.').waitFor();
	await page.reload();
	await settings.getByLabel('Model ID').waitFor();
	assert.equal(await settings.getByLabel('Model ID').inputValue(), 'fixture');
	console.log('Model setup and reload passed');
	await page.goto('/settings/connections');
	await button('Add Connection').first().click();
	await page.getByText('SQLite', { exact: true }).click();
	await page.getByTestId('connection-field-database').fill('artists');
	await page.getByTestId('connection-field-path').fill(source);
	await button('Test Connection').click();
	await button('Create').click();
	await page.getByText('artists', { exact: true }).first().waitFor();
	console.log('SQLite connection passed');
	await page.goto('/terms');
	await button('Edit').first().click();
	await page.getByLabel('Description of Purchase').fill('Updated by the browser');
	await button('Save').first().click();
	await page.getByText('Updated by the browser', { exact: false }).first().waitFor();
	await page.reload();
	await page.getByText('Updated by the browser', { exact: false }).first().waitFor();
	console.log('Glossary edit persisted');
	await page.goto('/exploration');
	await page.locator('canvas').first().waitFor();
	await page.goto('/discovery?q=Purchase');
	await page.getByText('Purchase', { exact: true }).first().waitFor();
	await page.goto('/data');
	await page.getByText('demo', { exact: true }).first().waitFor();
	await page.goto('/chat');
	await page.getByText('Semantic Layer Not Ready').waitFor();
	console.log('Graph, search, catalog and chat passed');
	for (const path of [
		'/settings/users',
		'/settings/groups',
		'/settings/management',
		'/account/profile',
		'/account/api-tokens',
	]) {
		await page.goto(path);
		await page.waitForLoadState('networkidle');
		assert.ok(await page.getByLabel('User menu').isVisible(), path);
		if (path === '/settings/management') {
			await page.getByLabel('Conversation Memory', { exact: true }).waitFor();
			assert.equal(await page.getByText('Learn from Slack Channels').count(), 0);
			assert.equal(await page.getByText('Learn from App Chats').count(), 0);
		}
	}
	await page.goto('/settings/models');
	const reasoning = page.getByRole('form', { name: 'Reasoning', exact: true });
	await reasoning.getByLabel('Endpoint URL').fill(endpoint);
	await reasoning.getByLabel('Model ID').fill('test');
	await reasoning.getByRole('button', { name: 'Save' }).click();
	await reasoning.getByText('Settings saved.').waitFor();
	const session = await (await page.request.get('/api/auth/session')).json();
	const invite = await page.request.post('/api/invitations', {
		data: { email: 'viewer@example.org' },
		headers: { 'X-CSRF-Token': session.csrf_token },
	});
	assert.equal(invite.status(), 201);
	const second = await context.newPage();
	await second.goto(url + '/data');
	await second.getByLabel('User menu').waitFor();
	await page.getByLabel('User menu').click();
	await page.getByText('Sign Out', { exact: true }).click();
	await page.getByLabel('Email').waitFor();
	await second.getByLabel('Email').waitFor();
	await second.close();
	assert.equal((await page.request.get('/api/auth/session')).status(), 401);
	await page.goto((await invite.json()).url);
	await page.getByLabel(/New password/).fill(password);
	await page.getByLabel('Confirm password').fill(password);
	await button('Save password').click();
	await page.waitForURL('**/chat');
	await page.goto('/settings/users');
	await page.waitForURL('**/chat');
	assert.equal((await page.request.get('/api/users')).status(), 403);
	const question = page.getByRole('textbox', { name: 'Question', exact: true });
	await question.waitFor({ timeout: 120000 });
	await question.fill('How many tracks are there?');
	await button('Send message').click();
	// Local chat displays the executed row. The provider's pre-execution
	// draft must not replace it, even when the draft predicts the right count.
	const answer = page.getByText('tracks = 3503', { exact: true });
	await answer.waitFor({ timeout: 60000 });
	assert.equal(await page.getByText(/There are 3503 tracks/).count(), 0);
	await button('Send message').waitFor();
	await page.getByRole('heading', { name: 'Answer Details' }).waitFor();
	await page.getByText('artists » main', { exact: true }).waitFor();
	console.log('Automatic ingestion and live viewer chat passed');
	// A compiled catalog can temporarily lose its worker. Existing answers
	// remain readable, but neither a follow-up nor a retry can start a query.
	await page.waitForURL(/focus=/);
	const statusRoute = '**/api/semantic-compilation/status';
	await page.route(statusRoute, async (route) => {
		const response = await route.fetch();
		await route.fulfill({
			response,
			json: { ...(await response.json()), calculated: true, queryable: false },
		});
	});
	await question.waitFor({ state: 'hidden' });
	await answer.waitFor();
	// Give the reloaded transcript a final turn which would normally offer Retry.
	const conversation = new URL(page.url()).searchParams.get('focus');
	const viewer = await (await page.request.get('/api/auth/session')).json();
	const failed = "I couldn't finish that request";
	for (const turn of [
		{ role: 'user', content: 'Another question' },
		{ role: 'assistant', content: failed },
	]) {
		const saved = await page.request.post(`/api/conversations/${conversation}/messages`, {
			headers: { 'X-CSRF-Token': viewer.csrf_token },
			data: turn,
		});
		assert.equal(saved.status(), 201);
	}
	await page.reload();
	await answer.waitFor();
	await page.getByText(failed, { exact: true }).waitFor();
	assert.equal(await question.count(), 0);
	assert.equal(await button('Send message').count(), 0);
	assert.equal(await button('Retry').count(), 0);
	await page.unroute(statusRoute);
	await question.waitFor();
	await button('Retry').waitFor();
	await answer.waitFor();
	await page.getByText('artists » main', { exact: true }).waitFor();
	await button('Open Track in Data').click();
	await page.waitForURL('**/data?focus=*');
	assert.equal(new URL(page.url()).searchParams.get('focus').split('|').length, 3);
	console.log('Saved history and recovery after query readiness changes passed');
	assert.equal(await page.locator('nav a[href="/settings"]').count(), 0);
	assert.equal(await page.getByText('Settings', { exact: true }).count(), 0);
	console.log('Sign-out, invitation redemption and viewer restrictions passed');
	assert.deepEqual(errors, []);
} finally {
	child.stdin.end('\n');
	await browser.close();
	await closed;
}
