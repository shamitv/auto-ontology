// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import Link from 'next/link';
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { profilingApi } from '@/api/profiling';
import { Button } from '@/common/Button';
import { ConfirmModal } from '@/common/modal';
import { ButtonTheme, Size } from '@/enums/button';
import type { ConstraintPublication, ConstraintView, Finding } from '@/types/profiling';
import { cardClass, linkClass, Loading, Notice, Panel, Status } from './Elements';
import { Findings } from './Findings';
import { ConstraintForm, ConstraintRule } from './ConstraintForm';
import { label, profilePath, time } from './presentation';

const transitions: Partial<Record<ConstraintView['status'], ConstraintPublication['action'][]>> = {
	approved: ['stage', 'withdraw'],
	staged: ['verify', 'withdraw'],
	verified: ['activate', 'withdraw'],
	active: ['withdraw'],
	suspended: ['withdraw'],
};

const Publication = ({ item, reload }: { item: ConstraintView; reload: () => void }) => {
	const [action, setAction] = useState<ConstraintPublication['action'] | null>(null);
	const publication = useMutation({
		mutationFn: profilingApi.publishConstraint,
		retry: false,
		gcTime: 0,
		onSettled: () => {
			setAction(null);
			return reload();
		},
	});
	const actions = transitions[item.status];
	if (!actions) return null;
	return (
		<div className="flex flex-wrap items-center gap-2">
			{actions.map((next) => (
				<Button
					key={next}
					size={Size.SMALL}
					theme={next === 'withdraw' ? ButtonTheme.DangerOutline : ButtonTheme.Primary}
					disabled={publication.isPending}
					onClick={() => setAction(next)}
				>
					{label(next)}
				</Button>
			))}
			{publication.isError && (
				<p role="alert">
					{publication.error.message} Check the current status before trying again.
				</p>
			)}
			{action && (
				<ConfirmModal
					open
					title={label(action) + ' constraint'}
					tone={action === 'withdraw' ? 'danger' : 'default'}
					message={
						<>
							{item.term.name} · Version {item.version.slice(0, 12)}.{' '}
							{action === 'stage' && 'Prepare this version for verification.'}
							{action === 'verify' &&
								'Recheck the bindings and relationship evidence.'}
							{action === 'activate' &&
								'When enforcement is on, this version will govern generated SQL in its scope.'}
							{action === 'withdraw' &&
								'Previously active scopes remain protected until a replacement is verified and activated.'}
						</>
					}
					confirmLabel={label(action)}
					confirming={publication.isPending}
					onConfirm={() =>
						publication.mutate({ action, id: item.id, version: item.version })
					}
					onCancel={() => {
						if (!publication.isPending) setAction(null);
					}}
				/>
			)}
		</div>
	);
};

export const Constraints = ({
	owner,
	tableId,
	tablePath,
	profileId,
	effective,
	review,
	canReview,
	canPublish,
}: {
	owner: string;
	tableId: string;
	tablePath: string;
	profileId?: string;
	effective: Finding[];
	review: boolean;
	canReview: boolean;
	canPublish: boolean;
}) => {
	// Published and suspended versions outlive the snapshot selected in Discovery.
	const versions = useQuery({
		queryKey: ['profiling', owner, tableId, 'constraints'],
		queryFn: () => profilingApi.constraints(tableId),
		gcTime: 0,
		retry: false,
	});
	const data = versions.isSuccess ? versions.data : undefined;
	const visible = data?.constraints.filter((item) => canReview || item.status === 'active') ?? [];
	const candidates = new Map(
		(canReview ? (data?.candidates ?? []) : [])
			.filter((c) => c.profile_id === profileId)
			.map((c) => [c.comparison_id, c]),
	);
	const showFindings = !!profileId && (!review || candidates.size > 0);
	const links = useQuery({
		queryKey: ['profiling', owner, tableId, 'relationships', profileId],
		queryFn: () => profilingApi.relationships(tableId, profileId!),
		enabled: showFindings,
		gcTime: 0,
		retry: false,
	});
	const reload = async () => {
		await Promise.all([versions.refetch(), showFindings && links.refetch()]);
	};
	const eligible = (finding: Finding) =>
		finding.profile_id === profileId &&
		(finding.kind === 'relationship' || finding.kind === 'effective') &&
		finding.status === 'succeeded' &&
		!finding.observations.withheld &&
		candidates.has(finding.id);
	// Effective-date comparisons are returned on the profile rather than the joins endpoint.
	const findings = [...(links.data ?? []), ...effective];
	return (
		<>
			<Panel
				title="SQL constraints"
				hint="Discovery findings are advisory. Reviewed versions for this table are shown across all snapshots."
			>
				{versions.isError ? (
					<Notice retry={versions.refetch}>Unable to load SQL constraints.</Notice>
				) : !data ? (
					<Loading />
				) : (
					<>
						<div className="flex flex-wrap items-center gap-3 text-xs">
							<p role="status">
								{data.enabled
									? 'Enforcement is on. Active constraints apply to generated SQL.'
									: 'Enforcement is off. Saved versions have no effect on generated SQL.'}
							</p>
							<Button
								size={Size.SMALL}
								theme={ButtonTheme.Secondary}
								loading={versions.isFetching}
								onClick={reload}
							>
								Refresh status
							</Button>
						</div>
						{!visible.length && <p>No reviewed constraints are available.</p>}
						{visible.map((item) => (
							<article key={item.id} className={cardClass}>
								<header className="flex flex-wrap items-center gap-2">
									<h3 className="font-semibold [overflow-wrap:anywhere]">
										{item.term.name}
									</h3>
									<Status value={item.status} />
									<span className="text-xs">
										Version {item.version.slice(0, 12)} ·{' '}
										{time(item.updated_at)}
									</span>
								</header>
								{item.reason && <Notice>{label(item.reason)}</Notice>}
								{item.status === 'suspended' && (
									<p>
										Review the latest full snapshot and run discovery again if
										fresh evidence is needed.
									</p>
								)}
								{item.rule.blocked && data.enabled && (
									<Notice>
										Calculations in this scope are blocked until a replacement
										is verified and activated.
									</Notice>
								)}
								<ConstraintRule rule={item.rule} canReview={canReview} />
								<Link
									className={linkClass}
									href={
										profilePath(tablePath, 'relationships', item.profile_id) +
										'#finding-' +
										item.comparison_id
									}
								>
									View discovery evidence
								</Link>
								<details className="space-y-2 text-xs">
									<summary className="cursor-pointer font-medium">
										Version and publication history
									</summary>
									<code className="block break-all">{item.version}</code>
									<ol className="space-y-1">
										{item.history.map((event, i) => (
											<li key={i} className="[overflow-wrap:anywhere]">
												{label(event.action)} · {time(event.at)}
												{canReview && event.actor && ' · ' + event.actor}
												{canReview && event.rationale && (
													<p>{event.rationale}</p>
												)}
											</li>
										))}
									</ol>
								</details>
								{canPublish && (
									<Publication key={item.status} item={item} reload={reload} />
								)}
							</article>
						))}
					</>
				)}
			</Panel>
			{showFindings &&
				(links.isError ? (
					<Notice retry={links.refetch}>Unable to load relationships.</Notice>
				) : !links.data ? (
					<Loading />
				) : (
					<Panel
						title={review ? 'Relationships available for review' : 'Discovery evidence'}
					>
						<Findings
							items={review ? findings.filter(eligible) : findings}
							empty="No key or relationship checks are available for this snapshot."
							actions={(finding) =>
								eligible(finding) && (
									<ConstraintForm
										candidate={candidates.get(finding.id)!}
										reload={reload}
									/>
								)
							}
						/>
					</Panel>
				))}
		</>
	);
};
