// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { Readiness } from './Readiness';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { requests } from '@/api/requests';
import { field, action } from './Login';

const labels = {
	reasoning: 'Reasoning',
	embedding: 'Embeddings',
	non_reasoning: 'Non-reasoning',
	rerank: 'Reranking',
};
type Role = keyof typeof labels;
type Masked = {
	endpoint: string;
	model: string;
	has_key: boolean;
	managed: boolean;
	enabled: boolean;
};
type Models = { revision: number; roles: Record<Role, Masked> };
const path = 'configurations/models';
const key = ['model-settings'];

const ModelForm = ({ role, revision, value }: { role: Role; revision: number; value: Masked }) => {
	const cache = useQueryClient();
	const [enabled, setEnabled] = useState(
		value.enabled || role === 'reasoning' || role === 'embedding',
	);
	const [pending, setPending] = useState(false);
	const [error, setError] = useState('');
	const [notice, setNotice] = useState('');
	const [clear, setClear] = useState(false);
	const [url, setUrl] = useState(value.endpoint);
	const keep = value.has_key && value.endpoint === url && value.enabled;
	return (
		<form
			aria-label={labels[role]}
			className="rounded-xl border border-divider bg-surface-default p-6"
			onChange={() => {
				setError('');
				setNotice('');
			}}
			onSubmit={async (event) => {
				event.preventDefault();
				const form = event.currentTarget;
				const data = new FormData(form);
				const test =
					(event.nativeEvent as SubmitEvent).submitter?.getAttribute('value') === 'test';
				const candidate = {
					role,
					revision,
					enabled,
					endpoint: url,
					model: data.get('model') || '',
					api_key: clear ? '' : data.get('api_key') || undefined,
				};
				setPending(true);
				setError('');
				setNotice('');
				const result = test
					? await requests.post<{ dimensions: number | null }>(path + '/test', candidate)
					: await requests.put<Models>(path, candidate);
				setPending(false);
				if (result.error) {
					setError(result.message ?? 'Unable to validate settings.');
					return;
				}
				if ('roles' in result) {
					cache.setQueryData(key, result);
					void cache.invalidateQueries({ queryKey: ['setup-status'] });
					form.querySelector<HTMLInputElement>('[name=api_key]')!.value = '';
					setClear(false);
					setNotice('Settings saved.');
				} else
					setNotice(
						result.dimensions
							? 'Test passed · ' + result.dimensions + ' dimensions'
							: 'Test passed.',
					);
			}}
		>
			<div className="mb-4 flex items-center justify-between gap-3">
				<h2 className="font-semibold">{labels[role]}</h2>
				{value.managed ? (
					<span className="text-sm text-secondary">Managed at startup</span>
				) : role === 'non_reasoning' || role === 'rerank' ? (
					<label className="flex items-center gap-2 text-sm">
						<input
							type="checkbox"
							checked={enabled}
							disabled={pending}
							onChange={(event) => setEnabled(event.target.checked)}
						/>{' '}
						{role === 'rerank' ? 'Enable reranking' : 'Use separate model'}
					</label>
				) : (
					<span className="text-xs text-secondary">Required</span>
				)}
			</div>
			{!enabled && (
				<p className="mb-4 text-sm text-secondary">
					{role === 'non_reasoning'
						? 'Uses the reasoning model.'
						: 'Disabled. No ranking requests will be sent.'}
				</p>
			)}
			<fieldset
				disabled={pending || value.managed || !enabled}
				hidden={!enabled}
				className="grid gap-4 text-sm md:grid-cols-2"
			>
				<label className="md:col-span-2">
					Endpoint URL
					<input
						className={field}
						name="endpoint"
						type="url"
						required
						placeholder={
							role === 'rerank'
								? 'https://host/v1/rerank'
								: 'http://127.0.0.1:8080/v1'
						}
						value={url}
						onChange={(event) => setUrl(event.target.value)}
					/>
				</label>
				<label>
					Model ID
					<input className={field} name="model" required defaultValue={value.model} />
				</label>
				<label>
					API key (optional)
					<input
						disabled={clear}
						autoComplete="new-password"
						className={field}
						name="api_key"
						type="password"
						placeholder={keep ? 'Saved key' : 'Keyless'}
					/>
				</label>
				{keep && !value.managed && (
					<label className="md:col-span-2">
						<input
							type="checkbox"
							checked={clear}
							onChange={(event) => setClear(event.target.checked)}
						/>{' '}
						Remove saved key
					</label>
				)}
			</fieldset>
			{!value.managed && (
				<div className="mt-5 flex items-center gap-3">
					<button
						className="rounded-lg border border-divider px-4 py-2 text-sm font-medium hover:bg-action-light-hover disabled:opacity-50"
						disabled={pending || !enabled}
						value="test"
					>
						Test
					</button>
					<button disabled={pending} className={action} value="save">
						Save
					</button>
					<span className="text-sm text-secondary" role="status">
						{pending ? 'Checking…' : notice}
					</span>
				</div>
			)}
			{error && (
				<p role="alert" className="mt-3 text-sm text-error-text">
					{error}
				</p>
			)}
		</form>
	);
};

export const Models = () => {
	const query = useQuery({
		queryKey: key,
		queryFn: async () => {
			const result = await requests.get<Models>(path);
			if (result.error) throw Error(result.message);
			return result;
		},
	});
	const config = query.data;
	return (
		<main className="min-h-0 flex-1 overflow-y-auto p-6 md:p-10">
			<div className="mx-auto flex max-w-[900px] flex-col gap-5">
				<h1 className="text-2xl font-semibold">Model settings</h1>
				<p className="text-sm text-secondary">
					Use OpenAI-compatible services. Save tests each model before changing the active
					configuration. Then{' '}
					<Link to="/settings/connections" className="text-link underline">
						connect a data source
					</Link>
					.
				</p>
				<Readiness />
				{query.isError ? (
					<p role="alert">
						{query.error.message} <button onClick={() => query.refetch()}>Retry</button>
					</p>
				) : !config ? (
					<p>Loading…</p>
				) : (
					(Object.keys(labels) as Role[]).map((role) => (
						<ModelForm
							key={role}
							role={role}
							revision={config.revision}
							value={config.roles[role]}
						/>
					))
				)}
			</div>
		</main>
	);
};
