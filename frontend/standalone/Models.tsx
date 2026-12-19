// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { Readiness } from './Readiness';
import { useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { requests } from '@/api/requests';
import { field, action } from './Login';

import {
	useModels,
	labels,
	key,
	path,
	type Masked,
	type Role,
	type Models as ModelSettings,
} from './useModels';

const isDeepSeek = (url: string) =>
	URL.canParse(url) && new URL(url).origin === 'https://api.deepseek.com';

const ReviewerSettings = ({
	value,
	separate,
	pending,
	onChange,
}: {
	value: Masked;
	separate: boolean;
	pending: boolean;
	onChange: (separate: boolean) => void;
}) => (
	<div className="mb-4 space-y-3 text-sm">
		<p className="break-words">
			{value.model ? (
				<>
					{value.enabled ? 'Active reviewer' : 'Generating model'} ·{' '}
					<strong>{value.model}</strong> · {value.endpoint}
					{isDeepSeek(value.endpoint) && ' · Thinking ' + (value.thinking ?? 'enabled')}
				</>
			) : (
				'Set up the reasoning model to start reviewing queries.'
			)}
		</p>
		<p className="text-secondary">
			Each SQL proposal gets a fresh review call. The reviewer receives the question, SQL,
			query purpose, catalog descriptions, approved relationships and column profiles. The
			prompt excludes credentials and raw result rows. Review adds time and may incur API
			charges.
		</p>
		{!value.managed && (
			<fieldset disabled={pending} className="flex flex-wrap gap-x-6 gap-y-2">
				<legend className="sr-only">Reviewer selection</legend>
				<label className="flex items-center gap-2">
					<input
						type="radio"
						name="reviewer"
						checked={!separate}
						onChange={() => onChange(false)}
					/>
					Use generating model
				</label>
				<label className="flex items-center gap-2">
					<input
						type="radio"
						name="reviewer"
						checked={separate}
						onChange={() => onChange(true)}
					/>
					Use separate reviewer
				</label>
			</fieldset>
		)}
		{!separate && (
			<p className="text-secondary">
				{value.enabled && 'Save removes the separate reviewer and its saved key. '}
				Review follows the model that generates each query, including its endpoint and
				thinking mode.
			</p>
		)}
	</div>
);

const ModelForm = ({ role, revision, value }: { role: Role; revision: number; value: Masked }) => {
	const cache = useQueryClient();
	const reviewer = role === 'reviewer';
	const [enabled, setEnabled] = useState(
		value.enabled || role === 'reasoning' || role === 'embedding',
	);
	const [pending, setPending] = useState(false);
	const [error, setError] = useState('');
	const [notice, setNotice] = useState('');
	const [clear, setClear] = useState(false);
	// Inherited settings describe the active generator. A separate reviewer
	// starts with its own endpoint and credentials.
	const inherited = reviewer && !value.enabled;
	const [url, setUrl] = useState(inherited ? '' : value.endpoint);
	const keep = value.has_key && value.endpoint === url && value.enabled;
	const deepSeek =
		(role === 'reasoning' || role === 'non_reasoning' || reviewer) && isDeepSeek(url);
	const removeKey = clear && keep && !deepSeek;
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
				const candidate =
					reviewer && !enabled
						? { role, revision, enabled }
						: {
								role,
								revision,
								enabled,
								endpoint: url,
								model: data.get('model') || '',
								api_key: removeKey ? '' : data.get('api_key') || undefined,
								thinking: deepSeek ? data.get('thinking') : undefined,
							};
				setPending(true);
				setError('');
				setNotice('');
				const result = test
					? await requests.post<{ dimensions: number | null }>(path + '/test', candidate)
					: await requests.put<ModelSettings>(path, candidate);
				setPending(false);
				if (result.error) {
					setError(result.message ?? 'Unable to validate settings.');
					return;
				}
				if ('roles' in result) {
					cache.setQueryData(key, result);
					void cache.invalidateQueries({ queryKey: ['setup-status'] });
					form.querySelector<HTMLInputElement>('[name=api_key]')!.value = '';
					if (reviewer) setUrl(enabled ? result.roles.reviewer.endpoint : '');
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
				) : reviewer ? (
					<span className="text-xs text-secondary">Always on</span>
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
			{reviewer && (
				<ReviewerSettings
					value={value}
					separate={enabled}
					pending={pending}
					onChange={setEnabled}
				/>
			)}
			{!reviewer && !enabled && (
				<p className="mb-4 text-sm text-secondary">
					{role === 'non_reasoning'
						? 'Uses the reasoning model.'
						: 'Disabled. No ranking requests will be sent.'}
				</p>
			)}
			<fieldset
				key={inherited ? 'inherited' : 'configured'}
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
					<input
						className={field}
						name="model"
						required
						defaultValue={inherited ? '' : value.model}
						placeholder={deepSeek ? 'deepseek-flash' : undefined}
					/>
				</label>
				<label>
					API key{deepSeek ? '' : ' (optional)'}
					<input
						key={url}
						disabled={removeKey}
						autoComplete="new-password"
						className={field}
						name="api_key"
						type="password"
						required={deepSeek && !keep}
						placeholder={keep ? 'Saved key' : deepSeek ? 'Required' : 'Keyless'}
					/>
				</label>
				{deepSeek && (
					<>
						<label>
							DeepSeek thinking
							<select
								className={field}
								name="thinking"
								defaultValue={inherited ? 'enabled' : (value.thinking ?? 'enabled')}
							>
								<option value="enabled">Enabled</option>
								<option value="disabled">Disabled</option>
							</select>
						</label>
						<p className="self-end text-secondary">
							DeepSeek receives prompts and relevant source data. API charges apply.
						</p>
					</>
				)}
				{keep && !value.managed && !deepSeek && (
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
					<button
						disabled={pending || (inherited && !enabled)}
						className={action}
						value="save"
					>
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
	const query = useModels();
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
