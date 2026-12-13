// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

export type ProfilingSettings = {
	profiling_enabled: boolean;
	summaries_enabled: boolean;
	model_proposals_enabled: boolean;
	statement_timeout_s: number;
	item_timeout_s: number;
	statement_budget: number;
};
export type ProfileMode = 'sampled' | 'full';
export type InputTable = {
	id: string;
	name: string;
	schema_name: string;
	schema_id: string;
	database_id: string;
	columns: { id: string; name: string; dimension: string | null }[];
};
export type RunItem = {
	id: string;
	table_ids: string[];
	kind: string;
	status: string;
	failure_category: string | null;
	statements: number | null;
};
export type ProfileRun = {
	id: string;
	database_id: string | null;
	schema_ids: Record<string, string>;
	kind: 'profile' | 'discovery';
	mode: ProfileMode;
	status: string;
	requested_at: string;
	cancel_requested: boolean;
	table_names: Record<string, string>;
	items: RunItem[];
};
export type Segment = {
	table_id: string;
	measure_id: string;
	dimension_ids: string[];
	period_grain: 'day' | 'month' | 'year';
};
export type Reading = 'sum' | 'latest' | 'first' | 'maximum';
type Measure = { table: string; keys: string[]; amount: string; unit: string };
export type Experiment = {
	kind: 'experiment';
	left: Measure;
	right: Measure;
	population: { table: string; keys: string[] };
	sequence: string;
	issuer: string;
	message: string[];
	status: string;
	completed: string;
	target_status: string;
	event_date?: string;
	cohort: 'target_month' | 'all';
	valid_from?: string;
	valid_until?: string;
	independence_ref: string;
	alternatives: Reading[];
};
export type ScanRequest = { table_ids: string[]; mode: ProfileMode; segments: Segment[] };
export type DiscoveryRequest = {
	table_ids: string[];
	profile_id: string;
	checks?: Experiment[];
	model_proposals: boolean;
};
