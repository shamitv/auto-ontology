// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { requests } from './requests';
import type { ResponseWithError } from './types';
import type {
	ProfilingSettings,
	InputTable,
	ProfileRun,
	ScanRequest,
	DiscoveryRequest,
} from '@/types/profilingJobs';

type Ticket = { run_id: string };
const checked = async <T>(request: Promise<ResponseWithError<T>>): Promise<T> => {
	const result = await request;
	if (result.error) throw new Error(result.message || 'The request could not be completed.');
	return result;
};
export const jobs = {
	settings: () => checked(requests.get<ProfilingSettings>('profiling/settings')),
	save: (values: ProfilingSettings) =>
		checked(requests.put<ProfilingSettings>('profiling/settings', values)),
	inputs: (params: { table_id: string } | { profile_id: string }) =>
		checked(requests.get<InputTable[]>('profiling/inputs', params)),
	scan: (values: ScanRequest) => checked(requests.post<Ticket>('profiling/runs', values)),
	discover: (values: DiscoveryRequest) =>
		checked(requests.post<Ticket>('profiling/discovery_runs', values)),
	progress: (id: string) =>
		checked(requests.get<ProfileRun>(`profiling/runs/${encodeURIComponent(id)}`)),
	cancel: (id: string) =>
		checked(requests.post<ProfileRun>(`profiling/runs/${encodeURIComponent(id)}/cancel`)),
};
