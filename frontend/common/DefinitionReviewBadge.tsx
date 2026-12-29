// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { Hint } from '@/common/Hint';
import type { DefinitionReview } from '@/types/terms';

export const hasDefinitionReview = (item: DefinitionReview): boolean =>
	Boolean(item.needs_review || item.repair_reason?.trim() || item.source_repair_reason?.trim());

const ReasonBadge = ({
	label,
	reason,
	compact,
	warning = false,
}: {
	label: string;
	reason: string;
	compact: boolean;
	warning?: boolean;
}) => {
	const tone = warning
		? 'bg-warning-bg text-body dark:text-warning'
		: 'bg-link-hover-bg text-link-hover';
	const badge = (
		<span
			className={`inline-flex shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold whitespace-nowrap ${tone}`}
		>
			{label}
		</span>
	);
	return compact ? (
		<Hint text={reason}>
			<span>
				{badge}
				<span className="sr-only"> {reason}</span>
			</span>
		</Hint>
	) : (
		<div className="flex flex-wrap items-start gap-x-2 gap-y-1 text-sm text-body">
			{badge}
			<span className="wrap-anywhere">{reason}</span>
		</div>
	);
};

/** Source schema compatibility and human certification have separate indicators. */
export const DefinitionReviewBadge = ({
	review,
	compact = false,
}: {
	review: DefinitionReview;
	compact?: boolean;
}) => {
	if (!hasDefinitionReview(review)) return null;
	const repair = review.repair_reason?.trim();
	const sourceRepair = review.source_repair_reason?.trim();
	return (
		<div className="flex flex-col items-start gap-1">
			{review.needs_review ? (
				<ReasonBadge
					warning
					label="Needs review"
					reason={
						review.review_reason?.trim() ||
						'Check this description against the source data.'
					}
					compact={compact}
				/>
			) : repair ? (
				<ReasonBadge label="Automatically repaired" reason={repair} compact={compact} />
			) : null}
			{sourceRepair ? (
				<ReasonBadge
					label="Source column automatically repaired"
					reason={sourceRepair}
					compact={compact}
				/>
			) : null}
		</div>
	);
};
