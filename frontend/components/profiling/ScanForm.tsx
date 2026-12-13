// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useState, type FormEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { datasources } from '@/api/datasources';
import type { InputTable, ProfileMode, ScanRequest } from '@/types/profilingJobs';
import { TableType } from '@/enums/datasources';
import { fieldClass, Notice } from './Elements';

type Choice = { id: string; name: string };

export const TablePicker = ({
	choices,
	selected,
	onChange,
}: {
	choices: Choice[];
	selected: string[];
	onChange: (ids: string[]) => void;
}) => {
	const [filter, setFilter] = useState('');
	const visible = choices.filter((t) =>
		t.name.toLowerCase().includes(filter.trim().toLowerCase()),
	);
	return (
		<fieldset className="space-y-2">
			<legend className="font-medium">Tables · {selected.length} selected</legend>
			<div className="flex items-center gap-3">
				<input
					aria-label="Filter tables"
					placeholder="Filter tables"
					type="search"
					value={filter}
					onChange={(e) => setFilter(e.target.value)}
					className={fieldClass + ' flex-1'}
				/>
				<button
					type="button"
					className="text-xs font-medium hover:underline"
					onClick={() =>
						onChange([...new Set([...selected, ...visible.map((t) => t.id)])])
					}
				>
					Select visible
				</button>
				<button
					type="button"
					className="text-xs font-medium hover:underline"
					onClick={() => onChange([])}
				>
					Clear
				</button>
			</div>
			<div className="grid max-h-44 grid-cols-1 gap-x-3 overflow-y-auto rounded-lg border border-zinc-200 p-2 sm:grid-cols-2 dark:border-zinc-700">
				{visible.map((table) => (
					<label
						key={table.id}
						className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 hover:bg-zinc-100 dark:hover:bg-zinc-800"
					>
						<input
							className="accent-[#5e9400]"
							type="checkbox"
							checked={selected.includes(table.id)}
							onChange={(e) =>
								onChange(
									e.target.checked
										? [...selected, table.id]
										: selected.filter((i) => i !== table.id),
								)
							}
						/>
						<span className="break-all font-mono text-xs">{table.name}</span>
					</label>
				))}
				{!visible.length && (
					<p className="col-span-full p-2 text-secondary">No matching base tables</p>
				)}
			</div>
		</fieldset>
	);
};

const SourceSelect = ({
	title,
	id,
	options,
	setId,
}: {
	title: string;
	id: string;
	options: Choice[];
	setId: (id: string) => void;
}) => (
	<label className="grid min-w-0 gap-1 font-medium">
		{title}
		<select className={fieldClass} value={id} onChange={(e) => setId(e.target.value)} required>
			<option disabled value="">
				Select {title.toLowerCase()}
			</option>
			{options.map((opt) => (
				<option value={opt.id} key={opt.id}>
					{opt.name}
				</option>
			))}
		</select>
	</label>
);

export const ScanForm = ({
	anchor,
	submit,
}: {
	anchor: InputTable;
	submit: (request: ScanRequest) => void;
}) => {
	const [database, setDatabase] = useState(anchor.database_id);
	const [schema, setSchema] = useState(anchor.schema_id);
	const [selected, setSelected] = useState([anchor.id]);
	const [mode, setMode] = useState<ProfileMode>('sampled');
	const [dimension, setDimension] = useState('');
	const dbs = useQuery({
		queryKey: ['profiling', 'sources'],
		gcTime: 0,
		queryFn: async () => {
			const response = await datasources.getDBs();
			if (response.error) throw new Error('Databases unavailable.');
			return response.data.map(({ id, name }) => ({ id, name }));
		},
	});
	const schemas = useQuery({
		queryKey: ['profiling', 'schemas', database],
		gcTime: 0,
		queryFn: async () => {
			const response = await datasources.getSchemasForDatabase(database);
			if (response.error) throw new Error('Schemas unavailable.');
			return response.data.map(({ id, schema_name }) => ({ id, name: schema_name }));
		},
	});
	const tables = useQuery({
		queryKey: ['profiling', 'tables', schema],
		gcTime: 0,
		enabled: !!schema,
		queryFn: async () => {
			const response = await datasources.getTablesForSchema(schema);
			if (response.error) throw new Error('Tables unavailable.');
			return response.data
				.filter((t) => t.table_type === TableType.BASE_TABLE)
				.map(({ id, name }) => ({ id, name }));
		},
	});
	const dimensions = anchor.columns.filter((c) => c.dimension);
	const segmentable = selected.includes(anchor.id) && dimensions.length > 0 && mode === 'full';
	const error = dbs.error ?? schemas.error ?? tables.error;
	const start = (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		const data = new FormData(event.currentTarget);
		const segments: ScanRequest['segments'] =
			segmentable && dimension
				? [
						{
							table_id: anchor.id,
							measure_id: String(data.get('measure')),
							dimension_ids: [dimension],
							period_grain: 'month',
						},
					]
				: [];
		submit({ table_ids: selected, mode, segments });
	};
	return (
		<form id="profile-request" onSubmit={start} className="space-y-5">
			<div className="grid gap-3 sm:grid-cols-2">
				<SourceSelect
					title="Database"
					id={database}
					options={dbs.data ?? []}
					setId={(id) => {
						setDatabase(id);
						setSchema('');
						setSelected([]);
					}}
				/>
				<SourceSelect
					title="Schema"
					id={schema}
					options={schemas.data ?? []}
					setId={(id) => {
						setSchema(id);
						setSelected([]);
					}}
				/>
			</div>
			{error ? (
				<Notice>{error.message}</Notice>
			) : tables.isLoading ? (
				<p role="status">Loading base tables…</p>
			) : (
				schema && (
					<TablePicker
						key={schema}
						choices={tables.data ?? []}
						selected={selected}
						onChange={setSelected}
					/>
				)
			)}
			<fieldset className="grid gap-3 sm:grid-cols-2">
				<legend className="mb-2 font-medium">Coverage</legend>
				{(['sampled', 'full'] as const).map((value) => (
					<label
						className={`flex cursor-pointer items-start gap-2 rounded-lg border p-3 ${mode === value ? 'border-[#76b900] bg-[#76b900]/5' : 'border-zinc-200 dark:border-zinc-700'}`}
						key={value}
					>
						<input
							type="radio"
							className="mt-1 accent-[#5e9400]"
							name="mode"
							checked={mode === value}
							onChange={() => setMode(value)}
						/>
						<span>
							<strong className="font-medium">
								{value === 'sampled' ? 'Sampled' : 'Full'}
							</strong>
							<span className="mt-1 block text-xs text-secondary">
								{value === 'sampled'
									? 'Up to 1,000 rows per table. Rare values may be missed.'
									: 'All visible rows. Required for discovery checks.'}
							</span>
						</span>
					</label>
				))}
			</fieldset>
			{segmentable && (
				<div className="grid gap-3 sm:grid-cols-2">
					<label className="grid gap-1">
						Break down {anchor.name} by
						<select
							className={fieldClass}
							value={dimension}
							onChange={(e) => setDimension(e.target.value)}
						>
							<option value="">No breakdown</option>
							{dimensions.map((c) => (
								<option key={c.id} value={c.id}>
									{c.name} · {c.dimension}
								</option>
							))}
						</select>
					</label>
					{dimension && (
						<label className="grid gap-1">
							Numeric measure
							<select className={fieldClass} name="measure" required defaultValue="">
								<option value="" disabled>
									Choose column
								</option>
								{anchor.columns
									.filter((c) => c.id !== dimension)
									.map((c) => (
										<option key={c.id} value={c.id}>
											{c.name}
										</option>
									))}
							</select>
						</label>
					)}
				</div>
			)}
			{mode === 'full' && (
				<p className="rounded-lg bg-amber-50 p-3 text-xs text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
					A full scan reads every visible row and can sort large tables. Consider running
					during a quieter period.
				</p>
			)}
		</form>
	);
};
