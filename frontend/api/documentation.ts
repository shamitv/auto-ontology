// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { requests } from './requests';
import type { ResponseWithError } from './types';
import type {
	DocumentationDecision,
	DocumentationDictionary,
	DocumentationFormat,
	DocumentationSettings,
	DocumentationSource,
} from '@/types/documentation';

const path = 'documentation';

const read = async <T>(request: Promise<ResponseWithError<T>>): Promise<T> => {
	const result = await request;
	if (result.error) {
		if (result.status === 409) {
			throw Error(result.message ?? 'The evidence changed. Review the latest version.');
		}
		throw Error(result.message ?? 'Documentation is unavailable.');
	}
	return result;
};

export const documentationApi = {
	sources: () => read(requests.get<{ sources: DocumentationSource[] }>(path)),
	dictionary: (database_name: string) =>
		read(requests.get<DocumentationDictionary>(path + '/dictionary', { database_name })),
	refresh: (settings: DocumentationSettings) => read(requests.post(path + '/refresh', settings)),
	decide: (decision: DocumentationDecision) => read(requests.post(path + '/decision', decision)),
	preflight: (database_name: string) =>
		read(
			requests.get<{
				warnings: string[];
				revision?: string;
				issues?: {
					severity: 'warning' | 'error';
					destination: 'all' | 'native' | 'ossie' | 'cortex';
					objects: string[];
					reason: string;
					remedy: string;
				}[];
			}>(path + '/preflight', { database_name }),
		),
	export: (database_name: string, format: DocumentationFormat, revision?: string) =>
		read(
			requests.postBlob(path + '/export', {
				database_name,
				format,
				...(revision ? { revision } : {}),
			}),
		),
};
