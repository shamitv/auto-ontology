// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { Routes, Route, Navigate } from 'react-router-dom';
import { Readiness } from './Readiness';
import { useQuery } from '@tanstack/react-query';
import { Models } from './Models';
import { GroupsManager } from '@/app/settings/groups/GroupsManager';
import { UsersManager } from '@/app/settings/users/UsersManager';
import { ThemesView } from '@/app/settings/themes/ThemesView';
import { ProfilingSettingsForm } from '@/app/settings/profiling/ProfilingSettingsForm';
import { ManagementForm } from '@/app/settings/management/ManagementForm';
import Zones from '@/app/settings/zones/page';
import Tags from '@/app/settings/tags/page';
import Rules from '@/app/settings/rules/page';
import Files from '@/app/settings/file-management/page';
import SemanticInput from '@/app/settings/semantic-input/page';
import Interchange from '@/app/settings/import-export/page';
import { ConnectionsView } from '@/components/connectionsPage/ConnectionsView';
import { EnvConnectionsSection } from '@/components/connectionsPage/EnvConnectionsSection';
import { connectionsApi } from '@/api/connections';
import { requests } from '@/api/requests';
import { sqlQueryTimeoutApi } from '@/api/settings';
import { FEATURE_FLAG_DEFAULTS, type FeatureFlagKey } from '@/lib/featureFlags';

const Connections = () => {
	const query = useQuery({
		queryKey: ['startup-sources'],
		queryFn: async () => {
			const [res, managed] = await Promise.all([
				connectionsApi.getEnv(),
				connectionsApi.isEnvSource(),
			]);
			if (res.error || managed.error) throw Error('Connections unavailable');
			return { labels: res.data, managed };
		},
	});
	if (!query.data)
		return (
			<button onClick={() => query.refetch()}>
				{query.isError ? 'Retry loading connections' : 'Loading connections…'}
			</button>
		);
	return (
		<main className="flex min-h-0 flex-1 flex-col overflow-auto p-10">
			<div className="mx-auto flex w-full max-w-[900px] flex-1 flex-col">
				<Readiness showReviews />
				<ConnectionsView
					documentation
					envSection={
						query.data.managed ? (
							<EnvConnectionsSection
								connectionStrings={query.data.labels}
								error={null}
							/>
						) : null
					}
				/>
			</div>
		</main>
	);
};
const Management = () => {
	const query = useQuery({
		queryKey: ['management'],
		staleTime: 0,
		queryFn: async () => {
			const [flags, timeout, list, external] = await Promise.all([
				requests.get<{ flags: { key: FeatureFlagKey; enabled: boolean }[] }>(
					'configurations/feature-flags',
				),
				sqlQueryTimeoutApi.get(),
				connectionsApi.getAll(),
				connectionsApi.isEnvSource(),
			]);
			if (flags.error || timeout.error || list.error || external.error)
				throw Error('Settings unavailable');
			return {
				initialFlags: {
					...FEATURE_FLAG_DEFAULTS,
					...Object.fromEntries(flags.flags.map((f) => [f.key, f.enabled])),
				},
				initialTimeoutSeconds: timeout.seconds,
				hasDatabases: external || list.count > 0,
			};
		},
	});
	if (!query.data)
		return (
			<button onClick={() => query.refetch()}>
				{query.isError ? 'Retry loading settings' : 'Loading settings…'}
			</button>
		);
	return <ManagementForm {...query.data} />;
};
const Settings = () => (
	<Routes>
		<Route path="models" element={<Models />} />
		<Route path="connections" element={<Connections />} />
		<Route path="groups" element={<GroupsManager />} />
		<Route path="users" element={<UsersManager />} />
		<Route path="themes" element={<ThemesView />} />
		<Route path="profiling" element={<ProfilingSettingsForm />} />
		<Route path="management" element={<Management />} />
		<Route path="zones" element={<Zones />} />
		<Route path="tags" element={<Tags />} />
		<Route path="rules" element={<Rules />} />
		<Route path="file-management" element={<Files />} />
		<Route path="semantic-input" element={<SemanticInput />} />
		<Route path="import-export" element={<Interchange />} />
		<Route path="*" element={<Navigate replace to="/settings/connections" />} />
	</Routes>
);
export default Settings;
