// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSession } from '@/auth/auth-client';
import { userCan } from '@/auth/permissions';
import { Button } from '@/common/Button';
import { Modal } from '@/common/modal';
import { ButtonTheme } from '@/enums/button';
import { jobs } from '@/api/profilingJobs';
import { catalogPathFromFocusId } from '@/lib/data/data-catalog-path';
import type { ScanRequest, DiscoveryRequest, ProfileRun } from '@/types/profilingJobs';
import { ScanForm } from './ScanForm';
import { DiscoveryForm } from './DiscoveryForm';
import { Notice, Status, linkClass } from './Elements';
import { label, profilePath, time } from './presentation';

type Props = {
	tableId: string;
	allowScan: boolean;
	profileId?: string;
	onRefresh: (newSnapshot: boolean) => void;
};
type Action = 'scan' | 'discover' | 'progress';

// A tab can resume an active run after navigation, even with the dialog closed.
// Browsers that block storage can still track it in React state.
const storedRun = (key: string, value?: string | null) => {
	try {
		if (value === undefined) return window.sessionStorage.getItem(key);
		if (value === null) window.sessionStorage.removeItem(key);
		else window.sessionStorage.setItem(key, value);
	} catch {
		return null;
	}
	return null;
};

const active = (status: string) => status === 'queued' || status === 'running';
const Progress = ({ run, close }: { run: ProfileRun; close: () => void }) => {
	const client = useQueryClient();
	const cancel = useMutation({
		mutationFn: () => jobs.cancel(run.id),
		onSuccess: (value) => client.setQueryData(['profiling', 'run', run.id], value),
	});
	const done = run.items.filter((item) => !active(item.status)).length;
	return (
		<div className="space-y-4">
			<div className="flex flex-wrap items-center gap-2">
				<span className="font-semibold">
					{run.kind === 'discovery' ? 'Discovery' : `${label(run.mode)} scan`}
				</span>
				<Status value={run.status} />
				<span className="ml-auto text-xs text-secondary">{time(run.requested_at)}</span>
			</div>
			{!run.database_id ? (
				<Notice>Access to a participant changed. Run details are withheld.</Notice>
			) : (
				<div>
					<label className="text-xs">
						{done} of {run.items.length} {run.kind === 'profile' ? 'tables' : 'checks'}{' '}
						finished
						<progress
							className="mt-2 block h-2 w-full accent-[#76b900]"
							max={Math.max(run.items.length, 1)}
							value={done}
						/>
					</label>
				</div>
			)}
			<ul className="max-h-72 divide-y divide-zinc-200 overflow-auto dark:divide-zinc-700">
				{run.items.map((item) => (
					<li className="flex items-start justify-between gap-4 py-3" key={item.id}>
						<div className="min-w-0">
							{item.kind !== 'table' && (
								<div className="mb-1 font-medium">
									{label(item.kind)} · {item.statements} statements
								</div>
							)}
							<p className="break-all font-mono text-xs">
								{item.kind === 'table' && item.status === 'succeeded' ? (
									<Link
										className={linkClass}
										onClick={close}
										href={profilePath(
											catalogPathFromFocusId(
												[
													run.database_id,
													run.schema_ids[item.id],
													item.id,
												].join('|'),
											),
											'overview',
											run.id,
										)}
									>
										{run.table_names[item.id]}
									</Link>
								) : (
									item.table_ids.map((id) => run.table_names[id]).join(' · ')
								)}
							</p>
							{item.failure_category && (
								<p className="mt-1 text-xs text-secondary">
									{label(item.failure_category)}
								</p>
							)}
						</div>
						<Status value={item.status} />
					</li>
				))}
			</ul>
			{active(run.status) && (
				<div className="flex flex-wrap items-center justify-between gap-3">
					<p className="text-xs text-secondary">
						{run.cancel_requested
							? 'Stopping active work…'
							: 'Already published snapshots will remain available.'}
					</p>
					<Button
						theme={ButtonTheme.DangerOutline}
						loading={cancel.isPending}
						disabled={run.cancel_requested || cancel.isPending}
						onClick={() => cancel.mutate()}
					>
						Cancel run
					</Button>
				</div>
			)}
			{cancel.error && <Notice>{cancel.error.message}</Notice>}
		</div>
	);
};

const enqueue = (request: ScanRequest | DiscoveryRequest) => {
	if (!request.table_ids.length) throw new Error('Choose at least one table.');
	if ('profile_id' in request) {
		const experiment = request.checks?.[0];
		if (experiment) {
			if (experiment.alternatives.length < 2)
				throw new Error('Choose two or more interpretations.');
			if (!experiment.message.length)
				throw new Error('Choose at least one message identity column.');
			for (const side of [experiment.left, experiment.right, experiment.population]) {
				if (new Set(side.keys).size !== side.keys.length)
					throw new Error('Each key column must be distinct within a table.');
			}
			if (experiment.completed === experiment.target_status)
				throw new Error('Completed and target status must be different.');
			if (
				experiment.valid_until &&
				experiment.valid_from &&
				experiment.valid_until <= experiment.valid_from
			)
				throw new Error('Choose an end date after the start date.');
		}
		return jobs.discover(request);
	}
	return jobs.scan(request);
};

const RequestPanel = ({
	action,
	tableId,
	profileId,
	onStart,
}: {
	action: Exclude<Action, 'progress'>;
	tableId: string;
	profileId?: string;
	onStart: (id: string) => void;
}) => {
	const settings = useQuery({
		queryKey: ['profiling', 'settings'],
		queryFn: jobs.settings,
		retry: false,
		gcTime: 0,
	});
	const scope =
		action === 'discover' && profileId ? { profile_id: profileId } : { table_id: tableId };
	const inputs = useQuery({
		queryKey: ['profiling', 'inputs', scope],
		queryFn: () => jobs.inputs(scope),
		enabled: settings.data?.profiling_enabled === true,
		gcTime: 0,
		retry: false,
	});
	const request = useMutation({
		mutationFn: async (data: ScanRequest | DiscoveryRequest) => enqueue(data),
		onSuccess: (t) => onStart(t.run_id),
	});
	if (settings.isError || inputs.isError)
		return (
			<Notice
				retry={() => {
					if (settings.isError) void settings.refetch();
					else void inputs.refetch();
				}}
			>
				{settings.error?.message ?? inputs.error?.message}
			</Notice>
		);
	if (settings.data && !settings.data.profiling_enabled)
		return (
			<Notice>
				Manual profiling is disabled. Enable it in{' '}
				<Link className={linkClass} href="/settings/profiling">
					Profiling &amp; Discovery settings
				</Link>
				.
			</Notice>
		);
	if (!settings.data || !inputs.data) return <p role="status">Checking eligible tables…</p>;
	const limits = settings.data;
	return (
		<>
			<fieldset className="min-w-0" disabled={request.isPending}>
				{action === 'discover' && profileId ? (
					<DiscoveryForm
						tables={inputs.data}
						profileId={profileId}
						tableId={tableId}
						allowModel={limits.model_proposals_enabled}
						submit={request.mutate}
					/>
				) : (
					<ScanForm anchor={inputs.data[0]} submit={request.mutate} />
				)}
			</fieldset>
			<footer className="sticky -bottom-5 flex flex-wrap items-center justify-between gap-3 border-t border-zinc-200 bg-white py-4 dark:border-zinc-700 dark:bg-zinc-800">
				{request.error && (
					<p className="w-full text-sm text-red-700 dark:text-red-300" role="alert">
						{request.error.message}
					</p>
				)}
				<div className="flex flex-col gap-1 text-xs text-secondary">
					<span>
						{limits.statement_timeout_s}s per statement · {limits.item_timeout_s}s per{' '}
						{action === 'scan'
							? 'table'
							: `comparison · ${limits.statement_budget} statements total`}
					</span>
					<Link className={linkClass} href="/settings/profiling">
						Run limits
					</Link>
				</div>
				<Button
					type="submit"
					form="profile-request"
					loading={request.isPending}
					disabled={request.isPending}
				>
					{action === 'discover' ? 'Start discovery' : 'Start scan'}
				</Button>
			</footer>
		</>
	);
};

const Controls = ({
	tableId,
	allowScan,
	profileId,
	onRefresh,
	storageKey,
}: Props & { storageKey: string }) => {
	const [action, setAction] = useState<Action | null>(null);
	const [id, setId] = useState(() => storedRun(storageKey));
	const completed = useRef<string | null>(null);
	const query = useQuery({
		queryKey: ['profiling', 'run', id],
		queryFn: () => jobs.progress(id!),
		enabled: !!id,
		retry: false,
		gcTime: 0,
		refetchInterval: (q) => (q.state.data && active(q.state.data.status) ? 1500 : false),
	});
	const run = query.data;
	useEffect(() => {
		if (run && !active(run.status) && completed.current !== run.id) {
			completed.current = run.id;
			storedRun(storageKey, null);
			onRefresh(
				run.kind === 'profile' &&
					run.items.some((item) => item.id === tableId && item.status === 'succeeded'),
			);
		}
	}, [run, storageKey, tableId, onRefresh]);
	const start = (ticket: string) => {
		storedRun(storageKey, ticket);
		setId(ticket);
		setAction('progress');
	};
	const busy = !!run && active(run.status);
	return (
		<div className="flex flex-wrap gap-2">
			{id && (
				<Button theme={ButtonTheme.Secondary} onClick={() => setAction('progress')}>
					{busy ? 'Run in progress' : 'Run details'}
				</Button>
			)}
			{profileId && (
				<Button
					theme={ButtonTheme.Secondary}
					disabled={busy}
					onClick={() => setAction('discover')}
				>
					Run checks
				</Button>
			)}
			{allowScan && (
				<Button disabled={busy} onClick={() => setAction('scan')}>
					New scan
				</Button>
			)}
			<Modal
				open={!!action}
				onClose={() => setAction(null)}
				className="w-full max-w-2xl overflow-hidden text-sm"
			>
				<header className="flex items-center justify-between border-b border-zinc-200 px-6 py-4 dark:border-zinc-700">
					<h2 className="text-base font-semibold text-heading dark:text-zinc-100">
						{action === 'scan'
							? 'New profile scan'
							: action === 'discover'
								? 'Run discovery checks'
								: 'Run details'}
					</h2>
					<Button theme={ButtonTheme.Minimal} onClick={() => setAction(null)}>
						Close
					</Button>
				</header>
				<div className="max-h-[75dvh] space-y-5 overflow-auto px-6 py-5">
					{action === 'progress' ? (
						query.isError ? (
							<Notice retry={query.refetch}>{query.error.message}</Notice>
						) : run ? (
							<Progress run={run} close={() => setAction(null)} />
						) : (
							<p role="status">Loading run…</p>
						)
					) : (
						action &&
						allowScan && (
							<RequestPanel
								tableId={tableId}
								profileId={profileId}
								action={action}
								onStart={start}
							/>
						)
					)}
				</div>
			</Modal>
		</div>
	);
};

export const ProfilingActions = (props: Props) => {
	const { data } = useSession();
	if (
		!data?.user ||
		!userCan(
			{ id: data.user.id, role: data.user.role ?? null },
			{ semanticCompilation: ['manage'] },
		)
	)
		return null;
	const key = `profiling.run.${data.user.id}.${props.tableId}`;
	return <Controls key={key} storageKey={key} {...props} />;
};
