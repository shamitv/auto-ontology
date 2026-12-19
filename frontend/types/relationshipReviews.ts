// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

type Column = {
	schema_name: string | null;
	table_name: string;
	column_name: string;
};

export type RelationshipCandidate = Column & {
	attribute_id: string;
	non_null: number | null;
	matched: number | null;
	joined: number | null;
	distinct_values: number | null;
	unique: boolean | null;
	reason: string;
	status: 'pending' | 'approved' | 'rejected' | 'superseded';
	can_approve: boolean;
};

export type ReviewAction = 'approve' | 'reject';

export type RelationshipReview = Column & {
	child_id: string;
	version: string;
	observed_at: string;
	candidates: RelationshipCandidate[];
	history: {
		actor: string;
		at: string;
		action: ReviewAction;
		candidate: RelationshipCandidate;
	}[];
};

export type ReviewDecision = {
	database_name: string;
	child_id: string;
	version: string;
	attribute_id: string;
	action: ReviewAction;
};
