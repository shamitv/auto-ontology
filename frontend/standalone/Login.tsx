// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { useState, type FormEvent } from 'react';
import { requests } from '@/api/requests';
import { invitationsApi } from '@/api/invitations';
import { Icon, IconName } from '@/common/icons';
import { endSession, announceChange } from './session';

export const field =
	'w-full rounded-lg border border-divider bg-surface-default px-3 py-2 text-sm text-heading focus:outline-action';
export const action =
	'rounded-lg bg-action-button px-4 py-2 text-sm font-semibold text-on-button hover:bg-action-button-hover disabled:opacity-50';
export const Login = ({ ticket, change = false }: { ticket?: string; change?: boolean }) => {
	const [error, setError] = useState('');
	const [pending, setPending] = useState(false);
	const setup = Boolean(ticket || change);
	const submit = async (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		const form = new FormData(event.currentTarget);
		const password = String(form.get('password'));
		if (setup && password !== form.get('confirm')) {
			setError('Passwords do not match.');
			return;
		}
		setPending(true);
		setError('');
		let email = form.get('email');
		if (ticket) {
			const accepted = await invitationsApi.accept(ticket, password);
			if (accepted.error) {
				setPending(false);
				setError(accepted.message ?? 'Unable to accept invitation');
				return;
			}
			email = accepted.email;
		}
		const result = change
			? await requests.post('auth/change-password', {
					current_password: form.get('current_password'),
					password,
				})
			: await requests.post('auth/sign-in/email', { email, password });
		if (result.error) {
			setError(result.message ?? 'Please try again.');
			setPending(false);
			if (ticket) location.replace('/login');
			return;
		}
		if (change) {
			endSession();
			return;
		}
		announceChange();
		location.replace(ticket || location.pathname === '/login' ? '/' : location.href);
	};
	return (
		<main className="flex h-full items-center justify-center bg-surface-system px-6">
			<form
				className="flex w-full max-w-sm flex-col gap-5 rounded-2xl border border-divider bg-surface-default p-8 shadow-sm"
				onSubmit={submit}
			>
				<div className="flex items-center gap-2 text-lg font-semibold">
					<Icon className="size-7" name={IconName.NvidiaLogo} />
					Auto Ontology
				</div>
				<h1 className="text-xl font-semibold">
					{change ? 'Change password' : ticket ? 'Set your password' : 'Sign in'}
				</h1>
				{!ticket && !change && (
					<label className="text-sm">
						Email
						<input
							className={field}
							type="email"
							name="email"
							required
							autoComplete="username"
						/>
					</label>
				)}
				{change && (
					<label>
						Current password
						<input
							className={field}
							type="password"
							name="current_password"
							required
							autoComplete="current-password"
						/>
					</label>
				)}
				<label className="text-sm">
					{setup ? 'New password (12 or more characters)' : 'Password'}
					<input
						className={field}
						type="password"
						name="password"
						autoComplete={setup ? 'new-password' : 'current-password'}
						required
						minLength={setup ? 12 : 1}
						maxLength={1024}
					/>
				</label>
				{setup && (
					<label className="text-sm">
						Confirm password
						<input
							className={field}
							type="password"
							name="confirm"
							autoComplete="new-password"
							required
						/>
					</label>
				)}
				{error && (
					<p role="alert" className="text-sm text-error-text">
						{error}
					</p>
				)}
				<button className={action} disabled={pending} type="submit">
					{setup ? 'Save password' : 'Sign in'}
				</button>
			</form>
		</main>
	);
};
