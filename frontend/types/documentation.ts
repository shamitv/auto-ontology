// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

export type DocumentationSettings = {
	database_name: string;
	enabled: boolean;
	include_examples: boolean;
};

export type DocumentationSource = Omit<DocumentationSettings, 'database_name'> & {
	name: string;
	state: string;
	query_state?: string;
	last_documented?: string;
	documentation_error?: string;
	progress?: { status?: string; error?: string; processed?: number };
};

export type DocumentationAction = 'approve' | 'edit' | 'reject' | 'restore';
export type DocumentationDecision = {
	database_name: string;
	target_id: string;
	version: string;
	action: DocumentationAction;
	reason?: string;
	text?: string;
};

export type DocumentationItem = {
	target_id: string;
	table: string;
	column: string | null;
	kind: 'table' | 'column' | 'rule';
	original: string;
	text: string;
	basis: string;
	status:
		| 'reviewed'
		| 'unresolved'
		| 'withheld'
		| 'stale'
		| 'ambiguous'
		| 'snapshot_consistent'
		| 'contradicted'
		| 'insufficient';
	issue: string;
	observed_at?: string;
	version: string;
	decision: DocumentationAction | null;
	protected: boolean;
	history: {
		action: DocumentationAction;
		at?: string;
		actor?: string;
		reason?: string;
		text?: string;
	}[];
	evidence: Record<string, unknown>;
};

export type DocumentationDictionary = {
	run: {
		id: string;
		status: string;
		error?: string | null;
		usage?: Record<string, unknown>;
	} | null;
	items: DocumentationItem[];
};

export type DocumentationFormat = 'native' | 'ossie';
