// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import type { ReactNode } from 'react';
import type { Aggregate, Finding } from '@/types/profiling';
import { Grid, Notice, Status, Values, cardClass } from './Elements';
import { display, label, names, object, percent, records, time } from './presentation';

const checkNames: Record<string, string> = {
	quality: 'Column checks',
	key: 'Key candidates',
	relationship: 'Join impact',
	overlap: 'Event overlap',
	history: 'Changes in interpretation',
	effective: 'Effective dates',
	calendar: 'Expected events',
	replay: 'Message delivery',
	promotion: 'Promotion coverage',
	inventory: 'Inventory reconciliation',
	experiment: 'Competing formulas',
	reconcile: 'Independent reconciliation',
	allocation: 'Allocation limits',
};

const unit = (o: Aggregate, side: string) =>
	o[side + '_unit_column']
		? 'Column · ' + display(o[side + '_unit_column'])
		: display(o[side + '_unit']);

export const Inputs = ({ data }: { data: Aggregate }) => {
	const sides = ['left', 'right', 'population', 'subtract', 'mapping'].filter(
		(side) => data[side + '_table'],
	);
	if (!sides.length || data.withheld) return null;
	return (
		<details className="space-y-2">
			<summary className="cursor-pointer text-xs font-medium">
				Source tables and ordered keys
			</summary>
			<Grid
				title="Comparison inputs"
				headers={['Role', 'Table', 'Ordered keys', 'Measure', 'Unit']}
				rows={sides.map((side) => [
					label(side),
					display(data[side + '_table']),
					names(data[side + '_keys']),
					display(data[side + '_measure']),
					unit(data, side),
				])}
			/>
		</details>
	);
};

const Join = ({ observations: o }: { observations: Aggregate }) => {
	const sides = ['left', 'right'].map((s) => ({
		name: display(o[s + '_table']),
		keys: names(o[s + '_keys']),
		measure: display(o[s + '_measure']),
		unit: unit(o, s),
		counts: object(o[s]),
		amounts: object(object(o[s]).amounts),
	}));
	const amounts = sides.filter((s) => Object.keys(s.amounts).length);
	return (
		<>
			<div className="flex flex-wrap gap-2 text-xs">
				{sides.map(({ name, keys }, index) => (
					<span key={index}>
						<span className="font-semibold">{index === 0 ? 'Left' : 'Right'}</span> ·{' '}
						{name} {keys && '(' + keys + ')'}
					</span>
				))}
			</div>
			<Grid
				title="Directional match counts"
				headers={[
					'Side',
					'Rows',
					'Complete keys',
					'All NULL',
					'Partial',
					'Orphans',
					'Matched',
					'One match',
					'Multiple',
					'Many-to-many',
					'Max matches',
					'Coverage',
				]}
				rows={sides.map(({ counts: c }, idx) => [
					idx === 0 ? 'Left' : 'Right',
					display(c.rows),
					display(c.complete),
					display(c.all_null),
					display(c.partial),
					display(c.orphan),
					display(c.matched),
					display(c.one),
					display(c.multiple),
					display(c.many_to_many),
					display(c.max_matches),
					percent(typeof c.coverage === 'number' ? c.coverage * 100 : null),
				])}
			/>
			<p className="text-xs text-secondary dark:text-zinc-400">
				Coverage uses complete keys. An orphan has a complete key with no match on the other
				side.
			</p>
			<Values
				data={o}
				fields={{
					joined_rows: 'Joined rows',
					agreeing_keys: 'Agreeing keys',
					conflicts: 'Conflicts',
					distinct_events: 'Distinct events',
				}}
			/>
			{amounts.length > 0 && (
				<Grid
					title="Amount changes by join direction"
					headers={[
						'Table',
						'Measure',
						'Unit',
						'Before join',
						'After join',
						'Preaggregated',
						'Lost',
						'Repeated',
					]}
					rows={amounts.map(({ name, measure, unit, amounts: a }) => [
						name,
						measure,
						unit,
						display(a.original),
						display(a.joined),
						display(a.preaggregated),
						display(a.lost),
						display(a.repeated),
					])}
				/>
			)}
			{o.unresolved === true && (
				<Notice>Conflicts or incomplete keys prevent an exact event count.</Notice>
			)}
		</>
	);
};

const Summary = ({ item }: { item: Finding }) => {
	const o = item.observations;
	if (item.status !== 'succeeded' || o.withheld || !Object.keys(o).length)
		return (
			<Notice>
				{label(
					item.failure_category ??
						(o.withheld ? 'restricted_population' : 'no_measurements'),
				)}
			</Notice>
		);
	if (item.kind === 'relationship' || item.kind === 'overlap') return <Join observations={o} />;
	if (item.kind === 'key') {
		const candidates = records(o.candidates);
		const minimal = Array.isArray(o.minimal) ? o.minimal.map(names) : [];
		return (
			<>
				{!!minimal.length && <p>Minimal observed keys · {minimal.join(', ')}</p>}
				{candidates.length ? (
					<Grid
						title="Observed key candidates"
						headers={[
							'Ordered columns',
							'Scope',
							'Rows',
							'Missing',
							'Collisions',
							'Extra copies',
						]}
						rows={candidates.map((c) => [
							names(c.members),
							c.segmented ? 'By segment' : 'Whole table',
							display(c.population),
							display(c.missing),
							display(c.collisions),
							display(c.duplicate_count),
						])}
					/>
				) : (
					<Notice>No candidate counts available.</Notice>
				)}
			</>
		);
	}
	if (item.kind === 'quality') {
		const columns = records(o.columns);
		return columns.length ? (
			<Grid
				title="Column checks"
				headers={['Column', 'Non-NULL', 'Distinct', 'Possible key', 'Possible category']}
				rows={columns.map((c) => [
					display(c.name ?? c.column),
					display(c.non_null),
					display(c.distinct),
					display(c.candidate_key),
					display(c.possible_category),
				])}
			/>
		) : (
			<Notice>No column checks available.</Notice>
		);
	}
	if (item.kind === 'promotion') {
		const categories = ['named', 'blank', 'null', 'absent', 'explicit_none', 'multiple'].filter(
			(k) => Object.hasOwn(o, k),
		);
		return categories.length ? (
			<Grid
				title="Promotion code coverage"
				headers={['Category', 'Eligible', 'Observed', 'Positive', 'Zero', 'Negative']}
				rows={categories.map((k) => {
					const c = object(o[k]);
					return [
						label(k),
						display(c.eligible),
						display(c.observed),
						display(c.positive),
						display(c.zero),
						display(c.negative),
					];
				})}
			/>
		) : (
			<Notice>No promotion checks available.</Notice>
		);
	}
	const spans = records(o.spans);
	return (
		<>
			{typeof o.state === 'string' && <Status value={o.state} />}
			{!!names(o.operations) && <p>Tested operations · {names(o.operations)}</p>}
			<Values
				data={o}
				fields={{
					population: 'Population',
					eligible: 'Eligible',
					excluded: 'Excluded',
					controls: 'Controls',
					violations: 'Violations',
					missing_left: 'Missing left',
					missing_right: 'Missing right',
					signed_error: 'Signed error',
					absolute_error: 'Absolute error',
					shifted_periods: 'Shifted periods',
					shifted_amount: 'Shifted amount',
					agrees: 'All agree',
					events: 'Events',
					uncovered: 'Uncovered',
					single: 'One mapping',
					multiple: 'Several mappings',
					disagreements: 'Disagreements',
					invalid_intervals: 'Invalid intervals',
					overlaps: 'Overlaps',
					gaps: 'Gaps',
					expected: 'Expected events',
					missing: 'Absent records',
					measured_zero: 'Measured zeros',
					first_missing: 'First missing day',
					last_missing: 'Last missing day',
					logical: 'Messages',
					replays: 'Replays',
					ambiguous_ids: 'Ambiguous IDs',
					unreceived: 'Unreceived',
					ambiguous_sequence: 'Ambiguous order',
					out_of_order: 'Out of order',
					intervals: 'Intervals',
					unmapped: 'Unmapped',
					span_count: 'Spans',
					model: 'Model proposals',
					operation: 'Supported reading',
					basket: 'Basket',
					net: 'Net',
					unallocated: 'Unallocated',
					two_solutions: 'Multiple allocations',
					impossible: 'Impossible allocations',
				}}
			/>
			{typeof o.limitation === 'string' && <Notice>{label(o.limitation)}</Notice>}
			{spans.length > 0 && (
				<Grid
					title="Historical support"
					headers={[
						'Segment',
						'Reading',
						'First support',
						'Last support',
						'Informative events',
					]}
					rows={spans.map((s) => [
						display(s.segment),
						display(s.reading),
						display(s.first_support),
						display(s.last_support),
						display(s.informative_count),
					])}
				/>
			)}
		</>
	);
};

export const Findings = ({
	items,
	empty,
	actions,
}: {
	items: Finding[];
	empty: string;
	actions?: (item: Finding) => ReactNode;
}) =>
	items.length ? (
		<>
			{items.map((item) => (
				<article key={item.id} id={'finding-' + item.id} className={cardClass}>
					<div className="flex flex-wrap items-start justify-between gap-2">
						<div className="min-w-0">
							<h3 className="font-semibold text-heading dark:text-zinc-100">
								{checkNames[item.kind] ?? label(item.kind)}
							</h3>
							<p className="mt-1 text-xs text-secondary [overflow-wrap:anywhere] dark:text-zinc-400">
								{item.tables.map((t) => t.name).join(' · ')} ·{' '}
								{time(item.snapshot_at)}
							</p>
						</div>
						<Status value={item.status} />
					</div>
					{!item.observations.withheld && !!names(item.observations.declarations) && (
						<p className="text-xs">
							Declared constraints · {names(item.observations.declarations)}
						</p>
					)}
					<Summary item={item} />
					{item.status === 'succeeded' &&
						item.kind !== 'relationship' &&
						item.kind !== 'overlap' && <Inputs data={item.observations} />}
					{actions?.(item)}
				</article>
			))}
		</>
	) : (
		<Notice>{empty}</Notice>
	);
