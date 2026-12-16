// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useCallback } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { Table } from '@/types/datasources';
import type { HistoryEntry, Snapshot, TableProfile } from '@/types/profiling';
import { profilingApi } from '@/api/profiling';
import { userCan } from '@/auth/permissions';
import type { ResolvedUser } from '@/auth/resolve-user';
import { Icon, IconName } from '@/common/icons';
import { ProfilingActions } from '@/components/profiling/ProfilingActions';
import { DataProfile, DataQuality } from './ProfileViews';
import { History } from './History';
import { Constraints } from './Constraints';
import { Rules } from './Rules';
import { Loading, Notice, Status, fieldClass, linkClass } from './Elements';
import {
	display,
	isComplete,
	label,
	profilePath,
	selectedView,
	snapshotTitle,
	time,
	views,
	type View,
} from './presentation';

const unavailability: Record<string, string> = {
	no_profile: 'No successful profile is available yet.',
	unsupported_source: 'Profiling is available on PostgreSQL sources.',
	unsupported_table: 'Only base tables can be profiled.',
	no_eligible_columns: 'There are no eligible columns to profile.',
	tags_unavailable: 'Access checks are temporarily unavailable.',
	ambiguous_dimension: 'The table has conflicting dimension definitions.',
	excluded_unit: 'The unit needed to interpret this table is restricted.',
};

const Coverage = ({
	profile,
	latest,
	history,
	runId,
	choose,
}: {
	profile: Snapshot | null;
	latest: Snapshot | null;
	history: HistoryEntry[];
	runId?: string;
	choose: (id: string) => void;
}) => {
	const snapshots = history.filter(isComplete);
	return (
		<div className="flex flex-wrap items-center justify-between gap-3 text-xs">
			<div className="space-y-2">
				{profile && (
					<div className="flex flex-wrap items-center gap-2">
						<Status value={profile.mode} />
						<span>Snapshot · {time(profile.snapshot_at)}</span>
						<span>
							{display(profile.row_count)}{' '}
							{profile.mode === 'sampled' ? 'rows sampled' : 'rows examined'}
						</span>
					</div>
				)}
				{latest && (
					<div
						role="status"
						className="flex flex-wrap items-center gap-2 text-secondary dark:text-zinc-400"
					>
						<span>
							Latest attempt · {time(latest.requested_at)} · {label(latest.mode)}
						</span>
						<Status value={latest.status} />
						{latest.failure_category && <span>{label(latest.failure_category)}</span>}
					</div>
				)}
			</div>
			{!!snapshots.length && (
				<label className="flex min-w-0 flex-wrap items-center gap-2">
					Snapshot
					<select
						className={fieldClass + ' max-w-full'}
						value={runId ?? ''}
						onChange={(e) => choose(e.target.value)}
					>
						<option value="">Latest available (full preferred)</option>
						{runId && !profile && (
							<option value={runId} disabled>
								Selected snapshot unavailable
							</option>
						)}
						{(['full', 'sampled'] as const).map((mode) => (
							<optgroup key={mode} label={label(mode)}>
								{snapshots
									.filter((s) => s.mode === mode)
									.map((s) => (
										<option key={s.run_id} value={s.run_id}>
											{snapshotTitle(s)}
										</option>
									))}
							</optgroup>
						))}
					</select>
				</label>
			)}
		</div>
	);
};

// Keep every response private to this account, role, table and selected snapshot.
const DashboardBody = ({
	view,
	data,
	history,
	tablePath,
	owner,
	canReview,
	canPublish,
}: {
	view: View;
	data: TableProfile;
	history: HistoryEntry[];
	tablePath: string;
	owner: string;
	canReview: boolean;
	canPublish: boolean;
}) => {
	const { profile } = data;
	const profileId = profile?.run_id;
	const discoverable = profile?.mode === 'full' && profile.metric_version === 3;
	const constraints = (view === 'relationships' || view === 'review') && (
		<Constraints
			owner={owner}
			tableId={data.table_id}
			tablePath={tablePath}
			profileId={discoverable ? profileId : undefined}
			effective={data.findings.filter((f) => f.kind === 'effective')}
			review={view === 'review'}
			canReview={canReview}
			canPublish={canPublish}
		/>
	);
	if (view === 'history') return <History data={data} history={history} tablePath={tablePath} />;
	if (!profile)
		return (
			<>
				{constraints}
				<Notice>
					{unavailability[data.unavailable_reason ?? 'no_profile'] ??
						'This profile is unavailable.'}
				</Notice>
			</>
		);
	if (view === 'overview') return <DataProfile data={data} />;
	if (view === 'quality') return <DataQuality data={data} />;
	if (!discoverable)
		return (
			<>
				{constraints}
				<Notice>
					Discovery requires a full version 3 profile. Select one from the snapshot menu
					or request a full scan.
				</Notice>
			</>
		);
	return (
		<>
			{constraints}
			{view !== 'relationships' && (
				<Rules data={data} review={view === 'review'} canReview={canReview} owner={owner} />
			)}
		</>
	);
};

export const DiscoveryDashboard = ({
	table,
	tablePath,
	user,
}: {
	table: Table;
	tablePath: string;
	user: ResolvedUser | null;
}) => {
	const params = useSearchParams();
	const router = useRouter();
	const client = useQueryClient();
	const runId = params.get('run_id') || undefined;
	const view = selectedView(params.get('profile'));
	const owner = JSON.stringify([user?.id, user?.role]);
	const readable = !!user && userCan(user, { catalog: ['read'] });
	const canReview = !!user && userCan(user, { catalog: ['edit'] });
	const canPublish = !!user && userCan(user, { analysis: ['manage'] });
	const profile = useQuery({
		queryKey: ['profiling', owner, table.id, 'profile', runId],
		queryFn: () => profilingApi.table(table.id, runId),
		enabled: readable,
		gcTime: 0,
		retry: false,
		refetchInterval: (q) =>
			['queued', 'running'].includes(q.state.data?.latest_attempt?.status ?? '')
				? 3000
				: false,
	});
	const history = useQuery({
		queryKey: [
			'profiling',
			owner,
			table.id,
			'history',
			profile.data?.latest_attempt?.status,
			profile.data?.latest_attempt?.run_id,
		],
		queryFn: () => profilingApi.history(table.id),
		enabled: readable && profile.isSuccess,
		gcTime: 0,
		retry: false,
	});
	const refresh = useCallback(
		(newSnapshot: boolean) => {
			void client.invalidateQueries({ queryKey: ['profiling', owner, table.id] });
			if (runId && newSnapshot)
				router.replace(profilePath(tablePath, view), { scroll: false });
		},
		[client, owner, table.id, router, runId, tablePath, view],
	);
	if (!user) return <Loading />;
	if (!readable) return <Notice>Table discovery is unavailable for your account.</Notice>;
	const data = profile.isSuccess ? profile.data : undefined;
	const selected = data?.profile;
	const allowScan =
		!!data && (!data.unavailable_reason || data.unavailable_reason === 'no_profile');
	return (
		<div className="mx-auto w-full max-w-screen-2xl space-y-5 px-4 py-5 text-sm text-body sm:px-7 lg:px-10 dark:text-zinc-200">
			<header className="flex flex-wrap items-center justify-between gap-3">
				<div className="min-w-0">
					<Link
						href={tablePath}
						className={linkClass + ' inline-flex items-center gap-1 text-xs'}
					>
						<Icon
							name={IconName.ChevronRight}
							className="h-3 w-3 rotate-180"
							aria-hidden
						/>
						Table details
					</Link>
					<h1 className="mt-1.5 flex items-center gap-2 text-xl font-semibold tracking-tight text-heading dark:text-zinc-100">
						<Icon
							name={IconName.ChartBar}
							className="h-5 w-5 shrink-0 text-[#5e9400]"
							aria-hidden
						/>
						Discovery{' '}
						<span
							className="min-w-0 truncate font-mono text-sm font-normal text-secondary dark:text-zinc-400"
							title={table.name}
						>
							{table.name}
						</span>
					</h1>
				</div>
				{/* Keep progress mounted while a different snapshot loads. */}
				<ProfilingActions
					tableId={table.id}
					allowScan={allowScan}
					profileId={
						selected?.mode === 'full' &&
						selected.metric_version === 3 &&
						isComplete(selected)
							? selected.run_id
							: undefined
					}
					onRefresh={refresh}
				/>
			</header>
			<nav
				aria-label="Discovery views"
				className="flex flex-wrap gap-x-5 border-b border-zinc-200 dark:border-zinc-800"
			>
				{(Object.keys(views) as View[]).map((key) => (
					<Link
						key={key}
						scroll={false}
						href={profilePath(tablePath, key, runId)}
						aria-current={key === view ? 'page' : undefined}
						className={`border-b-2 py-2.5 text-sm font-medium ${key === view ? 'border-[#76b900] text-heading dark:text-zinc-100' : 'border-transparent text-secondary hover:text-heading dark:text-zinc-400 dark:hover:text-zinc-100'}`}
					>
						{views[key]}
					</Link>
				))}
			</nav>
			{profile.isError ? (
				<div className="space-y-3">
					<Notice retry={profile.refetch}>
						Unable to load this profile. The table, snapshot or permissions may have
						changed.
					</Notice>
					{runId && (
						<Link className={linkClass} href={profilePath(tablePath, view)}>
							Show the latest available profile
						</Link>
					)}
				</div>
			) : !data ? (
				<Loading />
			) : (
				<>
					<Coverage
						profile={data.profile}
						runId={runId}
						latest={data.latest_attempt}
						history={history.isSuccess ? history.data : []}
						choose={(id) =>
							router.push(profilePath(tablePath, view, id), { scroll: false })
						}
					/>
					{history.isError && (
						<Notice retry={history.refetch}>Snapshot history is unavailable.</Notice>
					)}
					{view === 'history' && history.isPending ? (
						<Loading />
					) : (
						<DashboardBody
							key={JSON.stringify([owner, view, selected?.run_id])}
							view={view}
							data={data}
							history={history.isSuccess ? history.data : []}
							tablePath={tablePath}
							owner={owner}
							canReview={canReview}
							canPublish={canPublish}
						/>
					)}
				</>
			)}
		</div>
	);
};
