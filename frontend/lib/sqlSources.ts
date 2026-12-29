// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { useQueries } from '@tanstack/react-query';
import { tokenizeSql } from '@/lib/sql';
import { searchApi, globalSearchItemsFromResponse } from '@/api/search';
import { SearchObjectType } from '@/enums/search';
import { catalogPathFromFocusId } from '@/lib/data/data-catalog-path';

export type Source = { name: string; table: string; schema: string | null; database?: string };

/** `"Sales"` -> `Sales`, `` `orders` `` -> `orders`; a bare name is returned as is. */
const unquote = (name: string): string => {
	if (name.startsWith('"') && name.endsWith('"')) return name.slice(1, -1).replace(/""/g, '"');
	if (name.startsWith('`') && name.endsWith('`')) return name.slice(1, -1);
	return name;
};

/** Words that may stand between FROM or JOIN and the relation without being part of it. */
const RELATION_PREFIXES = new Set(['lateral', 'only']);

/**
 * The tables a query reads, in order of first use: every `schema.table` after FROM or JOIN.
 * FROM inside a function call (`EXTRACT(HOUR FROM t)`, `SUBSTRING(s FROM 2)`) and in
 * `IS DISTINCT FROM` does not name a table, a name followed by `(` is a table function
 * (`generate_series(0, 23)`), and a name bound by WITH is the query's own result.
 */
export const sourcesOf = (sql: string, targetDb?: string): Source[] => {
	const tokens = tokenizeSql(sql).filter((t) => t.type !== 'space' && t.type !== 'comment');
	const lower = (i: number): string => tokens[i]?.text.toLowerCase() ?? '';

	// `name AS (` or `name (columns) AS (` binds a WITH name.
	const ctes = new Set<string>();
	tokens.forEach((token, i) => {
		if (token.type !== 'word') return;
		let j = i + 1;
		if (tokens[j]?.text === '(') {
			while (j < tokens.length && tokens[j].text !== ')') j++;
			j++;
		}
		if (lower(j) !== 'as') return;
		if (lower(j + 1) === 'not') j++;
		if (lower(j + 1) === 'materialized') j++;
		if (tokens[j + 1]?.text === '(') ctes.add(unquote(token.text).toLowerCase());
	});

	// Whether each open parenthesis is a function call, which a FROM inside cannot be a table of.
	const parens: boolean[] = [];
	const found = new Map<string, Source>();
	for (let i = 0; i < tokens.length; i++) {
		const text = tokens[i].text;
		if (text === '(') {
			parens.push(tokens[i - 1]?.type === 'word');
			continue;
		}
		if (text === ')') {
			parens.pop();
			continue;
		}
		const word = text.toLowerCase();
		if (tokens[i].type !== 'keyword' || (word !== 'from' && word !== 'join')) continue;
		if (word === 'from' && (parens[parens.length - 1] || lower(i - 1) === 'distinct')) continue;
		let j = i + 1;
		while (tokens[j]?.type === 'word' && RELATION_PREFIXES.has(lower(j))) j++;
		const parts: string[] = [];
		while (tokens[j]?.type === 'word') {
			parts.push(unquote(tokens[j].text));
			if (tokens[j + 1]?.text === '.') j += 2;
			else break;
		}
		if (parts.length === 0 || tokens[j + 1]?.text === '(') continue;
		if (parts.length === 1 && ctes.has(parts[0].toLowerCase())) continue;
		const name = parts.join('.');
		if (!found.has(name)) {
			found.set(name, {
				name,
				table: parts[parts.length - 1],
				database: targetDb,
				schema: parts.length > 1 ? parts[parts.length - 2] : null,
			});
		}
	}
	return [...found.values()];
};

export type SourceCrumb = { label: string; type: 'database' | 'schema'; href: string };

/** Where a table sits in the catalog: the page of the table and of each database and schema above it. */
export type ResolvedSource = { href: string; crumbs: SourceCrumb[] };

const dataRoot: ResolvedSource = { href: '/data', crumbs: [] };

/** A history entry can lack a database. Only a unique, matching path is safe to open. */
export const resolveSource = async (source: Source): Promise<ResolvedSource> => {
	const response = await searchApi.globalSearch({
		search_term: source.table,
		filters: {
			objects: [SearchObjectType.Table, SearchObjectType.View],
			description: false,
			synonyms: false,
			tag_names: false,
		},
	});
	const paths: ResolvedSource[] = [];
	for (const hit of globalSearchItemsFromResponse(response)) {
		if (hit.name?.toLowerCase() !== source.table.toLowerCase()) continue;
		const database = hit.breadcrumbs.find((c) => c.type === SearchObjectType.Db);
		const schema = hit.breadcrumbs.find((c) => c.type === SearchObjectType.Schema);
		if (!database?.id || !schema?.id || !hit.id) continue;
		if (source.database != null && database.name !== source.database) continue;
		if (source.schema != null && schema.name.toLowerCase() !== source.schema.toLowerCase())
			continue;

		const schemaPath = [database.id, schema.id].join('|');
		paths.push({
			href: catalogPathFromFocusId([schemaPath, hit.id].join('|')),
			crumbs: [
				{
					label: database.name,
					type: 'database',
					href: catalogPathFromFocusId(database.id),
				},
				{ label: schema.name, type: 'schema', href: catalogPathFromFocusId(schemaPath) },
			],
		});
	}
	return paths.length === 1 ? paths[0] : dataRoot;
};

/** Share lookups between the answer and details without reusing another answer's database. */
export const useResolvedSources = (sources: Source[]): Map<string, ResolvedSource> => {
	const lookups = useQueries({
		queries: sources.map((source) => ({
			queryKey: ['chat-source', source.database, source.schema, source.table],
			queryFn: () => resolveSource(source),
		})),
	});
	const resolved = new Map<string, ResolvedSource>();
	lookups.forEach(({ data, isError }, index) => {
		if (data || isError) resolved.set(sources[index].name, data ?? dataRoot);
	});
	return resolved;
};
