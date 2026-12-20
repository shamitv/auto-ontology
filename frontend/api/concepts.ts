// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { requests } from './requests';
import type { Concept, ConceptDecision } from '@/types/concepts';

const path = 'documentation/concepts';

export const conceptsApi = {
	list: async (database_name: string) => {
		const result = await requests.get<{ items: Concept[] }>(path, { database_name });
		if (result.error) throw new Error(result.message ?? 'Concepts are unavailable.');
		return result.items;
	},
	decide: async (decision: ConceptDecision) => {
		const result = await requests.post(path + '/decision', decision);
		if (result.error) throw new Error(result.message ?? 'Refresh before deciding.');
	},
};
