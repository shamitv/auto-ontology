// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useState, type FormEvent } from 'react';
import type { InputTable, DiscoveryRequest, Reading, Experiment } from '@/types/profilingJobs';
import { fieldClass } from './Elements';
import { TablePicker } from './ScanForm';

const readings: Record<Reading, string> = {
	sum: 'Sum',
	latest: 'Latest',
	first: 'First',
	maximum: 'Maximum',
};
const text = (data: FormData, key: string) => String(data.get(key) ?? '').trim();
const values = (data: FormData, key: string) =>
	data
		.getAll(key)
		.map((v) => String(v).trim())
		.filter(Boolean);

export const experimentFromForm = (data: FormData): Experiment => {
	const unit = text(data, 'unit');
	const event_date = text(data, 'event_date');
	return {
		kind: 'experiment',
		left: {
			table: text(data, 'left'),
			keys: values(data, 'left_key'),
			amount: text(data, 'left_amount'),
			unit,
		},
		right: {
			table: text(data, 'right'),
			keys: values(data, 'right_key'),
			amount: text(data, 'right_amount'),
			unit,
		},
		population: { table: text(data, 'population'), keys: values(data, 'population_key') },
		issuer: text(data, 'issuer'),
		sequence: text(data, 'sequence'),
		message: values(data, 'message'),
		completed: text(data, 'completed'),
		target_status: text(data, 'target_status'),
		status: text(data, 'status'),
		independence_ref: text(data, 'independence_ref'),
		alternatives: values(data, 'alternatives').filter((op): op is Reading =>
			Object.hasOwn(readings, op),
		),
		cohort: event_date && text(data, 'monthly') ? 'target_month' : 'all',
		...(event_date
			? {
					event_date,
					valid_from: text(data, 'valid_from') || undefined,
					valid_until: text(data, 'valid_until') || undefined,
				}
			: {}),
	};
};

type Side = 'left' | 'right' | 'population';
const sides: Side[] = ['left', 'right', 'population'];
const titles = { left: 'Updates', right: 'Independent receipts', population: 'Status records' };
const colClass = fieldClass + ' w-full font-normal';
const choice = (c: { id: string; name: string }) => (
	<option key={c.id} value={c.id}>
		{c.name}
	</option>
);
const ColumnSelect = ({
	name,
	label,
	table,
	optional = false,
	onChange,
}: {
	name: string;
	label: string;
	table: InputTable;
	optional?: boolean;
	onChange?: (value: string) => void;
}) => (
	<label className="grid min-w-0 gap-1">
		{label}
		<select
			key={table.id}
			name={name}
			className={colClass}
			defaultValue=""
			required={!optional}
			onChange={(e) => onChange?.(e.target.value)}
		>
			<option value="" disabled={!optional}>
				{optional ? 'None' : 'Select column'}
			</option>
			{table.columns.map(choice)}
		</select>
	</label>
);

const ExperimentFields = ({
	tables,
	focus,
	allowModel,
}: {
	tables: InputTable[];
	focus: string;
	allowModel: boolean;
}) => {
	const [ids, setIds] = useState({ left: focus, right: '', population: '' });
	const [width, setWidth] = useState(1);
	const [dated, setDated] = useState(false);
	const byId = (side: Side) => tables.find((t) => t.id === ids[side]);
	const [left, right, population] = sides.map(byId);
	return (
		<>
			<div className="grid gap-3 sm:grid-cols-3">
				{sides.map((side) => (
					<label key={side} className="grid min-w-0 gap-1 font-medium">
						{titles[side]}
						<select
							name={side}
							className={colClass}
							value={ids[side]}
							required
							onChange={(e) => {
								setIds({ ...ids, [side]: e.target.value });
								if (side === 'left') setDated(false);
							}}
						>
							<option disabled value="">
								Select table
							</option>
							{tables
								.filter(
									(t) => t.id === ids[side] || !Object.values(ids).includes(t.id),
								)
								.map((t) =>
									choice({ id: t.id, name: `${t.schema_name}.${t.name}` }),
								)}
						</select>
					</label>
				))}
			</div>
			{left && right && population && (
				<>
					<fieldset className="space-y-3 rounded-lg bg-zinc-50 p-3 dark:bg-zinc-800">
						<legend className="font-medium">Match rows across tables</legend>
						<p className="text-xs text-secondary">
							Choose corresponding key columns in the same order.
						</p>
						{Array.from({ length: width }, (_, i) => (
							<div className="grid gap-3 sm:grid-cols-3" key={i}>
								{sides.map((side) => (
									<ColumnSelect
										key={side}
										name={side + '_key'}
										label={`${titles[side]} key ${i + 1}`}
										table={byId(side)!}
									/>
								))}
							</div>
						))}
						<div className="flex gap-4 text-xs font-semibold">
							{width < 12 && (
								<button type="button" onClick={() => setWidth(width + 1)}>
									+ Add key column
								</button>
							)}
							{width > 1 && (
								<button type="button" onClick={() => setWidth(width - 1)}>
									Remove last key
								</button>
							)}
						</div>
					</fieldset>
					<div className="grid gap-3 sm:grid-cols-3">
						<ColumnSelect name="left_amount" label="Reported quantity" table={left} />
						<ColumnSelect name="right_amount" label="Received quantity" table={right} />
						<label className="grid gap-1">
							Common unit
							<input name="unit" className={colClass} required />
						</label>
						<ColumnSelect name="issuer" label="Issuer" table={left} />
						<ColumnSelect name="sequence" label="Update sequence" table={left} />
						<ColumnSelect
							name="event_date"
							label="Event date (optional)"
							table={left}
							optional
							onChange={(v) => setDated(!!v)}
						/>
						<ColumnSelect name="status" label="Status column" table={population} />
						<label className="grid gap-1">
							Completed status
							<input name="completed" className={colClass} required />
						</label>
						<label className="grid gap-1">
							Target status
							<input name="target_status" className={colClass} required />
						</label>
					</div>
					{dated && (
						<div className="grid items-end gap-3 sm:grid-cols-3">
							<label className="grid gap-1">
								From (inclusive)
								<input type="date" name="valid_from" className={colClass} />
							</label>
							<label className="grid gap-1">
								Until (exclusive)
								<input type="date" name="valid_until" className={colClass} />
							</label>
							<label className="flex gap-2 pb-2">
								<input type="checkbox" name="monthly" />
								Target month only
							</label>
						</div>
					)}
					<fieldset>
						<legend className="font-medium">Message identity</legend>
						<p className="mt-1 text-xs text-secondary">
							Select the update columns that together identify one message.
						</p>
						<div className="mt-2 flex max-h-32 flex-wrap gap-3 overflow-auto">
							{left.columns.map((c) => (
								<label key={c.id} className="flex gap-2 text-xs">
									<input type="checkbox" name="message" value={c.id} />
									{c.name}
								</label>
							))}
						</div>
					</fieldset>
					<label className="grid gap-1">
						Why are the receipts independent?
						<input
							className={colClass}
							required
							name="independence_ref"
							placeholder="Reference the source documentation or control"
						/>
					</label>
					<fieldset>
						<legend className="mb-2 font-medium">
							Compare at least two interpretations
						</legend>
						<div className="flex flex-wrap gap-4">
							{Object.entries(readings).map(([op, label]) => (
								<label key={op} className="flex gap-2">
									<input
										type="checkbox"
										name="alternatives"
										defaultChecked={op === 'sum' || op === 'latest'}
										value={op}
									/>
									{label}
								</label>
							))}
						</div>
						{allowModel && (
							<label className="mt-3 flex gap-2">
								<input type="checkbox" name="model" />
								Request model suggestions using eligible summaries
							</label>
						)}
					</fieldset>
				</>
			)}
		</>
	);
};

export const DiscoveryForm = ({
	tables,
	profileId,
	tableId,
	allowModel,
	submit,
}: {
	tables: InputTable[];
	profileId: string;
	tableId: string;
	allowModel: boolean;
	submit: (value: DiscoveryRequest) => void;
}) => {
	const [advanced, setAdvanced] = useState(false);
	const [selected, setSelected] = useState(tables.map((t) => t.id));
	const start = (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		if (!advanced) {
			submit({ profile_id: profileId, table_ids: selected, model_proposals: false });
			return;
		}
		const data = new FormData(event.currentTarget);
		const check = experimentFromForm(data);
		submit({
			profile_id: profileId,
			table_ids: [check.left.table, check.right.table, check.population.table],
			checks: [check],
			model_proposals: data.has('model'),
		});
	};
	return (
		<form id="profile-request" className="space-y-5" onSubmit={start}>
			<label className="grid gap-1 font-medium">
				Check type
				<select
					value={advanced ? 'experiment' : 'auto'}
					onChange={(e) => setAdvanced(e.target.value === 'experiment')}
					className={colClass}
				>
					<option value="auto">Automatic quality, key and join checks</option>
					<option value="experiment" disabled={tables.length < 3}>
						Business rule experiment
					</option>
				</select>
			</label>
			{advanced ? (
				<ExperimentFields tables={tables} focus={tableId} allowModel={allowModel} />
			) : (
				<>
					<p className="text-xs text-secondary">
						Use the selected full snapshot to check quality and test declared keys and
						relationships. A business rule experiment needs three tables profiled
						together.
					</p>
					<TablePicker
						choices={tables.map((t) => ({
							id: t.id,
							name: `${t.schema_name}.${t.name}`,
						}))}
						selected={selected}
						onChange={setSelected}
					/>
				</>
			)}
			<p className="rounded-lg bg-amber-50 p-3 text-xs text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
				Checks can reread all selected tables and controls. Comparisons that exceed the
				remaining budget are skipped.
			</p>
		</form>
	);
};
