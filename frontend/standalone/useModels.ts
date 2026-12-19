// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { useQuery } from '@tanstack/react-query';
import { requests } from '@/api/requests';

export const labels = {
	reasoning: 'Reasoning',
	reviewer: 'SQL reviewer',
	embedding: 'Embeddings',
	non_reasoning: 'Non-reasoning',
	rerank: 'Reranking',
};
export type Role = keyof typeof labels;
export type Masked = {
	endpoint: string;
	model: string;
	has_key: boolean;
	managed: boolean;
	enabled: boolean;
	thinking: 'enabled' | 'disabled' | null;
};
export type Models = { revision: number; roles: Record<Role, Masked> };
export const path = 'configurations/models';
export const key = ['model-settings'];

export const useModels = () =>
	useQuery({
		queryKey: key,
		queryFn: async () => {
			const result = await requests.get<Models>(path);
			if (result.error) throw Error(result.message);
			return result;
		},
	});
