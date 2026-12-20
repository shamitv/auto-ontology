// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import type { DocumentationAction } from './documentation';

export type ConceptLink = {
	role: 'recorded_in' | 'related_to' | 'derived_from';
	via: string | null;
	schema: string;
	table: string;
	column: string | null;
	concept_id: string | null;
	focus: string;
};

export type ConceptText = {
	name: string;
	definition: string;
	grain: string;
	unit: string;
	links: ConceptLink[];
};

export type Concept = {
	id: string;
	published: ConceptText | null;
	proposed?: ConceptText | null;
	version?: string;
	published_version?: string;
	status?: 'reviewed' | 'unresolved' | 'stale';
	decision?: DocumentationAction | null;
	evidence?: Record<string, unknown>;
	history?: {
		version: string;
		action: DocumentationAction | 'draft';
		actor: string;
		at: string;
		reason: string;
		content: ConceptText | null;
		restorable: boolean;
	}[];
};

export type ConceptDecision = {
	database_name: string;
	id: string;
	version: string;
	published_version: string;
	action: DocumentationAction;
	reason: string;
	name?: string;
	definition?: string;
	keep_links?: number[];
	restore_version?: string;
};
