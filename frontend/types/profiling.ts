// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

/** Decimal measurements arrive as text to preserve their scale and precision. */
export type Measurement = string | number;
export type Aggregate = Record<string, unknown>;

export type Snapshot = {
	run_id: string;
	mode: 'full' | 'sampled';
	status: string;
	snapshot_at: string | null;
	requested_at: string;
	row_count: number | null;
	metric_version: number;
	duplicate_row_count: number | null;
	duplicate_unavailable_reason: string | null;
	failure_category: string | null;
};

export type HistoryEntry = Snapshot & {
	changes: {
		previous_run_id: string;
		row_count_delta: number;
		columns: {
			column_id: string;
			name: string;
			missing_percentage_points: Measurement | null;
			median_delta: Measurement | null;
			p95_delta: Measurement | null;
			flagged: boolean;
		}[];
	} | null;
};

type NumericStats = {
	min?: Measurement;
	max?: Measurement;
	mean?: Measurement;
	median?: Measurement;
	sum?: Measurement;
	p05?: Measurement;
	p25?: Measurement;
	p75?: Measurement;
	p95?: Measurement;
	stddev_pop?: Measurement;
	variance_pop?: Measurement;
	finite_count?: number;
	zero_count?: number;
	negative_count?: number;
	outliers?: { count?: number | null; unavailable_reason?: string | null };
	histogram?: {
		lower: Measurement;
		upper: Measurement;
		count: number;
		upper_inclusive: boolean;
	}[];
	histogram_unavailable_reason?: string | null;
	unavailable_reason?: string | null;
};

export type ColumnProfile = {
	column_id: string;
	name: string;
	data_type: string;
	non_null_count: number | null;
	null_count: number | null;
	blank_count: number | null;
	missing_count: number | null;
	empty_count: number | null;
	whitespace_count: number | null;
	populated_count: number | null;
	repeated_count: number | null;
	missing_percentage: number | null;
	distinct_count: number | null;
	distinct_ratio: number | null;
	unavailable: Record<string, string>;
	withheld: boolean;
	statistics: {
		numeric?: NumericStats;
		category?: { ranked_counts: number[] };
		temporal?: Aggregate;
		text?: Aggregate;
		unavailable?: Record<string, string>;
	};
};

export type Segment = {
	measure: string;
	dimensions: { name: string; role: string; key: string }[];
	time_basis?: string | null;
	period_grain?: string | null;
	groups: (Aggregate & {
		population_count: number;
		period_start?: string;
		mean_change?: Measurement | null;
		numeric: NumericStats;
	})[];
	unavailable_reason?: string | null;
};

type Entity = { id: string; name: string };

export type Finding = {
	id: string;
	kind: string;
	run_id: string;
	profile_id: string;
	status: string;
	snapshot_at: string | null;
	tables: Entity[];
	observations: Aggregate;
	failure_category: string | null;
};

export type TableProfile = {
	table_id: string;
	table_name: string;
	profile: Snapshot | null;
	latest_attempt: Snapshot | null;
	columns: ColumnProfile[];
	segments: Segment[];
	findings: Finding[];
	unavailable_reason?: string | null;
};

export type Hypothesis = {
	id: string;
	run_id: string;
	profile_id: string;
	comparison_id: string;
	snapshot_at: string;
	kind: string;
	verdict: string;
	origin: string;
	formula: {
		operation?: string;
		measure?: string;
		sequence?: string;
		date?: string;
		unit?: string;
	};
	limitation: string | null;
	tables: Entity[];
	review_action: string | null;
	publication_status: string | null;
	current: boolean;
};

export type Evidence = Hypothesis & {
	version: string;
	evidence: Aggregate;
	alternatives: Hypothesis[];
	terms: Entity[];
	reviews: { action: string; reviewed_at: string; reviewer?: string; rationale?: string }[];
	definitions: {
		id: string;
		definition_hash: string;
		question: string;
		term_id: string;
		aliases: string[];
		status: string | null;
		publication_id: string | null;
	}[];
};

export type Binding = {
	version: string;
	term_id: string;
	question: string;
	aliases: string[];
};

export type DefinitionPreview = { definition_hash: string; contract: Aggregate };

export type ReviewRequest = { version: string; rationale: string } & (
	| { action: 'approve'; binding: Binding; definition_hash: string }
	| { action: 'reject' | 'request_evidence' }
);

export type ReviewReceipt = {
	id: string;
	definition_id: string | null;
	definition_hash: string | null;
};
