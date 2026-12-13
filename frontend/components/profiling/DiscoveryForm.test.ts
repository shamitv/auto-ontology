// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it, vi } from 'vitest';
import { experimentFromForm } from './DiscoveryForm';

vi.mock('./Elements', () => ({ fieldClass: '' }));
vi.mock('./ScanForm', () => ({ TablePicker: () => null }));

describe('experimentFromForm', () => {
	it('keeps corresponding composite keys and message columns in form order', () => {
		const data = new FormData();
		for (const key of ['region', 'order']) {
			data.append('left_key', 'update_' + key);
			data.append('right_key', 'receipt_' + key);
			data.append('population_key', 'status_' + key);
		}
		data.append('message', 'source');
		data.append('message', 'id');
		data.set('unit', ' kg ');
		for (const op of ['sum', 'latest', 'unknown', 'first', 'maximum', '__proto__'])
			data.append('alternatives', op);
		expect(experimentFromForm(data)).toMatchObject({
			left: { keys: ['update_region', 'update_order'], unit: 'kg' },
			right: { keys: ['receipt_region', 'receipt_order'], unit: 'kg' },
			population: { keys: ['status_region', 'status_order'] },
			message: ['source', 'id'],
			alternatives: ['sum', 'latest', 'first', 'maximum'],
		});
	});

	it('applies date bounds and the monthly cohort only when an event date is selected', () => {
		const data = new FormData();
		data.set('event_date', 'posted');
		data.set('valid_from', '2026-01-01');
		data.set('valid_until', '2026-02-01');
		expect(experimentFromForm(data).cohort).toBe('all');
		data.set('monthly', 'on');
		expect(experimentFromForm(data)).toMatchObject({
			event_date: 'posted',
			cohort: 'target_month',
			valid_from: '2026-01-01',
			valid_until: '2026-02-01',
		});
		data.set('event_date', '');
		const undated = experimentFromForm(data);
		expect(undated.cohort).toBe('all');
		for (const key of ['event_date', 'valid_from', 'valid_until'])
			expect(undated).not.toHaveProperty(key);
	});
});
