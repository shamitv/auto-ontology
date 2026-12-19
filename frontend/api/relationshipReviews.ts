// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { requests } from './requests';
import type { RelationshipReview, ReviewDecision } from '@/types/relationshipReviews';

const path = 'semantic-compilation/relationship-reviews';

export const relationshipReviewsApi = {
	list: async (source: string) => {
		const result = await requests.get<RelationshipReview[]>(path, { database_name: source });
		if (result.error) throw Error(result.message);
		return result;
	},
	decide: async (decision: ReviewDecision) => {
		const result = await requests.post<{ saved: boolean }>(path, decision);
		if (result.error || !result.saved)
			throw Error(result.message ?? 'Could not save this decision.');
	},
};
