// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

const label = (key: string, value: unknown) => {
	// Local citation keys are meaningful to the worker. Prefer the actual
	// binding for readers comparing evidence across several sources.
	if (value && typeof value === 'object' && /^[TCDLRV][\d.L]*$/.test(key)) {
		const record = value as Record<string, unknown>;
		if (record.parent_measure) return 'Calculation · ' + record.parent_measure;
		if (record.reference)
			return (
				'Relationship · ' +
				record.child +
				'.' +
				record.reference +
				' → ' +
				record.parent +
				'.' +
				record.target
			);
		if (record.group) return 'Distribution · ' + record.group;
		if (record.measure) return 'Row comparison · ' + record.measure;
		if (record.field) return 'Field · ' + record.field;
		if (record.table) return 'Table · ' + record.table;
	}
	return key.replaceAll('_', ' ').replace(/^./, (letter) => letter.toUpperCase());
};

const summary = (value: unknown) => {
	if (value == null || value === '') return 'Not recorded';
	if (typeof value === 'boolean') return value ? 'Yes' : 'No';
	if (typeof value === 'number')
		return Number.isInteger(value) ? value.toLocaleString() : String(value);
	return String(value);
};

// The worker sends permitted summaries only. Keep identifiers and descriptions
// as plain text, including when an administrator opens an unfamiliar source.
const EvidenceValue = ({ value }: { value: unknown }) => {
	if (Array.isArray(value)) {
		if (!value.length) return <>None</>;
		if (value.every((cell) => cell == null || typeof cell !== 'object'))
			return <>{value.map(summary).join(' · ')}</>;
		return (
			<ul className="space-y-2">
				{value.map((cell, index) => (
					<li className="rounded-md border border-divider px-3 py-1.5" key={index}>
						<EvidenceValue value={cell} />
					</li>
				))}
			</ul>
		);
	}
	if (value && typeof value === 'object') return <Evidence data={value} />;
	return <>{summary(value)}</>;
};

export const Evidence = ({ data }: { data: object }) => (
	<dl className="divide-y divide-divider text-sm tabular-nums [overflow-wrap:anywhere]">
		{Object.entries(data).map(([key, value]) => {
			const block = value !== null && typeof value === 'object';
			return (
				<div
					key={key}
					className={
						block ? 'py-2' : 'grid grid-cols-[minmax(6rem,2fr)_3fr] gap-3 py-1.5'
					}
				>
					<dt className={block ? 'mb-1.5 font-medium' : 'text-secondary'}>
						{label(key, value)}
					</dt>
					<dd className={block ? 'border-l-2 border-divider pl-3' : ''}>
						<EvidenceValue value={value} />
					</dd>
				</div>
			);
		})}
	</dl>
);
