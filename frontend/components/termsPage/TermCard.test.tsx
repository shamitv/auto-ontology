// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { DefinitionReviewBadge, hasDefinitionReview } from '@/common/DefinitionReviewBadge';
import { CertificationStatus } from '@/enums/certification';
import type { DefinitionReview, Term } from '@/types/terms';
import { TermCard } from './TermCard';
import { TermsTable } from './TermsTable';

vi.mock('next/navigation', () => ({ useRouter: () => ({}) }));
vi.mock('@/common/icons', () => ({ Icon: () => null, IconName: {} }));
vi.mock('@/components/dataPage/CatalogListParts', () => ({
	CARD_SURFACE: '',
	TagsRow: () => null,
	StatBox: () => null,
}));
vi.mock('@/common/OwnerLabel', () => ({ OwnerLabel: () => null }));
vi.mock('@/lib/owners', () => ({ findOwner: () => null }));

const item = (review: DefinitionReview): Term => ({
	id: 't',
	name: 'Item',
	description: 'One item in the catalog.',
	synonyms: [],
	zones: [],
	name_certified: false,
	description_certified: false,
	certification: CertificationStatus.Pending,
	...review,
});

const renderCard = (review: DefinitionReview) => {
	return renderToStaticMarkup(
		<TermCard
			term={item(review)}
			owners={[]}
			stats={{ columnAttributes: 1, sqlAttributes: 0, relatedTerms: 0 }}
			onClick={vi.fn()}
		/>,
	);
};

describe('Glossary definition review', () => {
	it('keeps the neutral description and displays the reason as text', () => {
		const html = renderCard({ needs_review: true, review_reason: 'No evidence for <type>.' });
		expect(html).toContain('One item in the catalog.');
		expect(html).toContain('Needs review');
		expect(html).toContain('No evidence for &lt;type&gt;.');
	});

	it('does not flag a pending certification or a legacy record on its own', () => {
		expect(renderCard({ needs_review: false, review_reason: null })).not.toContain(
			'Needs review',
		);
		expect(renderCard({})).not.toContain('Needs review');
		expect(hasDefinitionReview({})).toBe(false);
	});

	it('shows a verified repair without requesting review or hiding the definition', () => {
		const repair = { needs_review: false, repair_reason: 'Removed <unit>.' };
		expect(hasDefinitionReview(repair)).toBe(true);
		const html = renderCard(repair);
		expect(html).toContain('One item in the catalog.');
		expect(html).toContain('Automatically repaired');
		expect(html).toContain('Removed &lt;unit&gt;.');
		expect(html).not.toContain('Needs review');
	});

	it('includes the review column on a page with only verified repairs', () => {
		const html = renderToStaticMarkup(
			<TermsTable
				terms={[item({ repair_reason: 'Removed a restriction.' })]}
				owners={[]}
				counts={{
					columnAttributes: new Map(),
					sqlAttributes: new Map(),
					related: new Map(),
				}}
			/>,
		);
		expect(html).toContain('Automatically repaired');
		expect(html).toContain('Removed a restriction.');
		expect(html).not.toContain('Needs review');
	});

	it('keeps a source column repair distinct from an open attribute review', () => {
		const source = { source_repair_reason: 'Removed an unsupported purpose.' };
		expect(hasDefinitionReview(source)).toBe(true);
		const review = { ...source, needs_review: true, review_reason: 'Confirm the unit.' };
		const html = renderToStaticMarkup(<DefinitionReviewBadge compact review={review} />);
		expect(html).toContain('Needs review');
		expect(html).toContain('Confirm the unit.');
		expect(html).toContain('Source column automatically repaired');
		expect(html).toContain('Removed an unsupported purpose.');
	});

	it('gives an open review priority over inconsistent repair metadata', () => {
		const html = renderCard({ needs_review: true, repair_reason: 'Old repair.' });
		expect(html).toContain('Needs review');
		expect(html).not.toContain('Old repair.');
		expect(html).not.toContain('Automatically repaired');
	});
});
