// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { documentationApi } from '@/api/documentation';
import type { DocumentationFormat, DocumentationSource } from '@/types/documentation';

const primary =
	'rounded-lg bg-action-button px-4 py-2 font-semibold text-on-button hover:bg-action-button-hover disabled:opacity-50';
const secondary =
	'rounded-lg border border-divider bg-surface-default px-3 py-2 font-medium hover:bg-action-light-hover disabled:opacity-50';

const Export = ({ source }: { source: string }) => {
	const check = useQuery({
		queryKey: ['documentation', 'preflight', source],
		queryFn: () => documentationApi.preflight(source),
		staleTime: 0,
	});
	const issues = check.data?.issues ?? [];
	const blocked = (format: DocumentationFormat) =>
		issues.some(
			(issue) =>
				issue.severity === 'error' &&
				(issue.destination === 'all' || issue.destination === format),
		);
	const download = useMutation({
		retry: false,
		onError: () => check.refetch(),
		mutationFn: async (format: DocumentationFormat) => {
			const { blob } = await documentationApi.export(source, format, check.data?.revision);
			const url = URL.createObjectURL(blob);
			const link = document.createElement('a');
			link.href = url;
			link.download = format === 'native' ? 'documentation.yaml' : 'ossie-model.zip';
			document.body.appendChild(link);
			link.click();
			link.remove();
			URL.revokeObjectURL(url);
		},
	});
	return (
		<section
			className="space-y-3 rounded-xl border border-divider bg-surface-default p-4"
			aria-label="Export options"
		>
			<h2 className="font-semibold">Export without sample values</h2>
			<p className="text-secondary">
				The native model preserves the catalog. The Apache Ossie package includes its
				semantic model, ontology and mapping. Review the definitions before sharing.
			</p>
			{check.isError ? (
				<div role="alert">
					{check.error.message}{' '}
					<button type="button" className="text-link" onClick={() => check.refetch()}>
						Retry export check
					</button>
				</div>
			) : check.isFetching || !check.data ? (
				<p role="status">Checking model coverage…</p>
			) : (
				<>
					{issues.length > 0 ? (
						(['error', 'warning'] as const).map((severity) => {
							const group = issues.filter((i) => i.severity === severity);
							if (!group.length) return null;
							return (
								<div
									key={severity}
									role={severity === 'error' ? 'alert' : undefined}
									className={
										severity === 'error'
											? 'rounded-lg bg-error-bg p-3'
											: 'rounded-lg bg-warning-bg p-3'
									}
								>
									<h3 className="font-medium">
										{severity === 'error'
											? 'Blocked exports'
											: 'Export warnings'}
									</h3>
									<ul className="mt-2 max-h-52 list-disc space-y-2 overflow-y-auto pl-5 [overflow-wrap:anywhere]">
										{group.map((issue, index) => (
											<li key={index}>
												<strong>
													{issue.destination.toUpperCase()}{' '}
													{issue.objects.join(', ')}
												</strong>{' '}
												{issue.reason} {issue.remedy}
											</li>
										))}
									</ul>
								</div>
							);
						})
					) : check.data.warnings.length > 0 ? (
						<div className="rounded-lg bg-warning-bg p-3">
							<h3 className="font-medium">Export warnings</h3>
							<ul className="mt-2 max-h-40 list-disc space-y-1 overflow-y-auto pl-5 [overflow-wrap:anywhere]">
								{check.data.warnings.map((warning, i) => (
									<li key={i}>{warning}</li>
								))}
							</ul>
						</div>
					) : (
						<p>No export warnings reported.</p>
					)}
					<div className="flex flex-wrap gap-3">
						<button
							type="button"
							className={secondary}
							disabled={download.isPending || blocked('native')}
							onClick={() => download.mutate('native')}
						>
							Download native YAML
						</button>
						<button
							type="button"
							className={secondary}
							disabled={download.isPending || blocked('ossie')}
							onClick={() => download.mutate('ossie')}
						>
							Download Apache Ossie ZIP
						</button>
					</div>
				</>
			)}
			{download.isPending && <p role="status">Preparing download…</p>}
			{download.isError && (
				<p role="alert" className="text-error-text">
					{download.error.message}
				</p>
			)}
		</section>
	);
};

export const Controls = ({
	source,
	busy,
	refresh,
}: {
	source: DocumentationSource;
	busy: boolean;
	refresh: () => Promise<unknown>;
}) => {
	const [panel, setPanel] = useState<'settings' | 'export' | null>(null);
	const [examples, setExamples] = useState(source.include_examples);
	const job = useMutation({
		mutationFn: (enabled: boolean) =>
			documentationApi.refresh({
				database_name: source.name,
				enabled,
				include_examples: enabled && examples,
			}),
		onSuccess: () => setPanel(null),
		onSettled: refresh,
	});
	const locked = busy || job.isPending;
	return (
		<>
			<div className="flex flex-wrap items-center gap-2">
				<button
					type="button"
					aria-expanded={panel === 'settings'}
					className={source.enabled ? secondary : primary}
					onClick={() => {
						setPanel(panel === 'settings' ? null : 'settings');
						setExamples(source.include_examples);
						job.reset();
					}}
					disabled={job.isPending}
				>
					{source.enabled ? 'Refresh evidence' : 'Set up documentation'}
				</button>
				<button
					type="button"
					aria-expanded={panel === 'export'}
					className={secondary}
					disabled={locked}
					onClick={() => setPanel(panel === 'export' ? null : 'export')}
				>
					Export
				</button>
			</div>
			{panel === 'settings' && (
				<section className="w-full space-y-3 rounded-xl border border-divider bg-surface-default p-4">
					<h2 className="font-semibold">Documentation settings for {source.name}</h2>
					<p className="text-secondary">
						Generate and review definitions with the configured model. It receives
						permitted metadata, descriptions and summary statistics. Existing decisions
						stay in the history.
					</p>
					<label className="flex items-start gap-2 font-medium">
						<input
							type="checkbox"
							className="mt-1"
							disabled={locked}
							checked={examples}
							onChange={(event) => setExamples(event.target.checked)}
						/>
						Allow the model to receive eligible example values from this database
					</label>
					<div className="flex flex-wrap items-center gap-3">
						<button
							type="button"
							className={primary}
							disabled={locked || source.state !== 'ready'}
							onClick={() => job.mutate(true)}
						>
							{source.enabled ? 'Refresh now' : 'Enable and generate'}
						</button>
						{source.enabled && (
							<button
								type="button"
								className={secondary}
								disabled={job.isPending}
								onClick={() => job.mutate(false)}
							>
								Disable documentation jobs
							</button>
						)}
						<button
							type="button"
							className="text-link"
							disabled={job.isPending}
							onClick={() => setPanel(null)}
						>
							Cancel
						</button>
					</div>
				</section>
			)}
			{panel === 'export' && !locked && (
				<div className="w-full">
					<Export source={source.name} />
				</div>
			)}
			{job.isPending && (
				<p role="status" className="w-full">
					Saving settings…
				</p>
			)}
			{job.isError && (
				<p role="alert" className="w-full text-error-text">
					{job.error.message}
				</p>
			)}
			{job.isSuccess && !panel && (
				<p role="status" className="w-full">
					{job.variables ? 'Documentation requested.' : 'Documentation jobs disabled.'}
				</p>
			)}
		</>
	);
};
