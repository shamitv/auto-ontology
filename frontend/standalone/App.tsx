// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { lazy, Suspense } from 'react';
import { Link, Routes, Route, Navigate, useSearchParams } from 'react-router-dom';
import { TooltipProvider } from '@nvidia/foundations-react-core';
import { useQuery } from '@tanstack/react-query';
import { requests } from '@/api/requests';
import { Role } from '@/enums/auth';
import { SearchObjectType } from '@/enums/search';
import { NavRail } from '@/common/NavRail';
import { AppTopBar } from '@/common/AppTopBar';
import { EllipsisTooltip } from '@/common/EllipsisTooltip';
import { BreadcrumbProvider } from '@/contexts/BreadcrumbContext';
import { SettingsPanelLayout } from '@/components/settings/SettingsPanelLayout';
import { Login } from './Login';
import type { Session } from './session';

const Profile = lazy(() =>
	import('@/app/account/profile/ProfileView').then((m) => ({ default: m.ProfileView })),
);
const Tokens = lazy(() =>
	import('@/components/apiTokensPage/ApiTokensView').then((m) => ({ default: m.ApiTokensView })),
);
const Discovery = lazy(() =>
	import('@/components/discoveryPage').then((m) => ({ default: m.DiscoveryView })),
);
const Analysis = lazy(() =>
	import('@/components/analysisPage').then((m) => ({ default: m.AnalysisView })),
);
const Analytics = lazy(() =>
	import('@/components/analyticsPage').then((m) => ({ default: m.AnalyticsView })),
);
const Chat = lazy(() => import('@/app/chat/page'));
const Data = lazy(async () => {
	const [{ DataWorkspaceView }, { ConceptLinks }] = await Promise.all([
		import('@/components/dataPage'),
		import('./documentation/Concepts'),
	]);
	return {
		default: () => (
			<DataWorkspaceView
				conceptLinks={(databaseName, table) => (
					<ConceptLinks databaseName={databaseName} table={table} />
				)}
			/>
		),
	};
});
const Terms = lazy(() => import('@/app/terms/page'));
const Exploration = lazy(() => import('@/app/exploration/page'));
const Settings = lazy(() => import('./Settings'));
const Documentation = lazy(() => import('./documentation/Documentation'));

export const App = ({ session }: { session: Session }) => {
	const admin = session.user.role === Role.Admin;
	const analysis = session.features.custom_analysis_enabled;
	const [query] = useSearchParams();
	const version = useQuery({
		queryKey: ['version'],
		queryFn: () => requests.get<{ version: string }>('version'),
	});
	const hidden = analysis
		? [SearchObjectType.PqlAnalysis]
		: [SearchObjectType.PqlAnalysis, SearchObjectType.Analysis];
	return (
		<TooltipProvider openDelayDuration={400} skipDelayDuration={0}>
			<EllipsisTooltip />
			<BreadcrumbProvider>
				<AppTopBar version={version.data?.version ?? ''} />
				<div className="flex min-h-0 flex-1">
					<NavRail isAdmin={admin} showAnalysis={analysis} showDocumentation />
					<div className="min-w-0 flex-1">
						<Suspense
							fallback={
								<p role="status" className="p-10">
									Loading…
								</p>
							}
						>
							<Routes>
								<Route
									path="/"
									element={
										<Navigate
											replace
											to={admin ? '/settings/models' : '/chat'}
										/>
									}
								/>
								<Route path="/login" element={<Navigate replace to="/" />} />
								<Route path="/chat" element={<Chat />} />
								<Route path="/data" element={<Data />} />
								<Route
									path="/documentation"
									element={<Documentation admin={admin} />}
								/>
								<Route
									path="/discovery"
									element={
										<Discovery
											initialQuery={query.get('q') ?? ''}
											handoverId={query.get('n') ?? ''}
											hiddenSearchTypes={hidden}
										/>
									}
								/>
								<Route path="/terms" element={<Terms />} />
								<Route path="/exploration" element={<Exploration />} />
								{analysis && (
									<Route
										path="/analysis"
										element={
											<Analysis
												customAnalysisEnabled
												pqlAnalysisEnabled={false}
											/>
										}
									/>
								)}
								{admin && <Route path="/analytics" element={<Analytics />} />}
								<Route
									path="/account/profile"
									element={
										<div className="flex h-full flex-col">
											<div className="flex justify-end bg-surface-system px-10 pt-4">
												<Link
													className="text-sm font-semibold text-link"
													to="/account/password"
												>
													Change password
												</Link>
											</div>
											<Profile />
										</div>
									}
								/>
								<Route path="/account/password" element={<Login change />} />
								{session.permissions.includes('apiToken:manage') && (
									<Route path="/account/api-tokens" element={<Tokens />} />
								)}
								{admin && (
									<Route
										path="/settings/*"
										element={
											<SettingsPanelLayout>
												<Settings />
											</SettingsPanelLayout>
										}
									/>
								)}
								<Route path="*" element={<Navigate replace to="/chat" />} />
							</Routes>
						</Suspense>
					</div>
				</div>
			</BreadcrumbProvider>
		</TooltipProvider>
	);
};
