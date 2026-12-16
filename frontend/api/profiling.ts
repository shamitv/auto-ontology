// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import type {
	Binding,
	ConstraintDraft,
	ConstraintList,
	ConstraintPreview,
	ConstraintPublication,
	ConstraintReview,
	ConstraintView,
	DefinitionPreview,
	Evidence,
	Finding,
	HistoryEntry,
	Hypothesis,
	ReviewReceipt,
	ReviewRequest,
	TableProfile,
} from '@/types/profiling';
import { requests } from './requests';
import type { ResponseWithError } from './types';

const table = (id: string) => `profiling/tables/${encodeURIComponent(id)}`;
const hypothesis = (id: string) => `profiling/hypotheses/${encodeURIComponent(id)}`;
const constraints = 'profiling/constraints';

const checked = async <T>(request: Promise<ResponseWithError<T>>): Promise<T> => {
	const result = await request;
	if (result.error) throw new Error(result.message || 'The request could not be completed.');
	return result;
};

export const profilingApi = {
	table: (tableId: string, runId?: string) =>
		checked(requests.get<TableProfile>(table(tableId), { run_id: runId })),
	history: (tableId: string) =>
		checked(requests.get<HistoryEntry[]>(`${table(tableId)}/history`)),
	relationships: (tableId: string, runId: string) =>
		checked(requests.get<Finding[]>(`${table(tableId)}/relationships`, { run_id: runId })),
	constraints: (tableId: string) =>
		checked(requests.get<ConstraintList>(constraints, { table_id: tableId })),
	previewConstraint: (draft: ConstraintDraft) =>
		checked(requests.post<ConstraintPreview>(`${constraints}/preview`, draft)),
	reviewConstraint: (decision: ConstraintReview) =>
		checked(requests.post<ConstraintView>(`${constraints}/reviews`, decision)),
	publishConstraint: (request: ConstraintPublication) =>
		checked(requests.post<ConstraintView>(`${constraints}/publications`, request)),
	hypotheses: (tableId: string, profileId: string) =>
		checked(
			requests.get<Hypothesis[]>('profiling/hypotheses', {
				table_id: tableId,
				profile_id: profileId,
			}),
		),
	evidence: (id: string) => checked(requests.get<Evidence>(`${hypothesis(id)}/evidence`)),
	preview: (id: string, binding: Binding) =>
		checked(requests.post<DefinitionPreview>(`${hypothesis(id)}/definition_preview`, binding)),
	review: (id: string, decision: ReviewRequest) =>
		checked(requests.post<ReviewReceipt>(`${hypothesis(id)}/reviews`, decision)),
};
