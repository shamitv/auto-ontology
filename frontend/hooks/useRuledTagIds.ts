// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

'use client';

/**
 * The ids of tags that some rule applies — what a tag pill marks with the
 * lightning icon. A tag carries no such flag itself, so the rules are read
 * once and shared by every pill on screen; a rule written elsewhere in the app
 * re-reads them.
 */

import { useSyncExternalStore } from 'react';

import { rulesApi } from '@/api/rules';
import { useSession } from '@/auth/auth-client';
import { userCan } from '@/auth/permissions';
import { useRulesChanged } from '@/hooks/useRulesChanged';

let cache: Set<string> | null = null;
let inflight: Promise<Set<string>> | null = null;
// A refresh asked for while a read is under way: that read may predate the change.
let stale = false;
const subscribers = new Set<() => void>();

const load = (): Promise<Set<string>> => {
	if (inflight != null) {
		stale = true;
		return inflight;
	}
	inflight = (async () => {
		const ids = new Set<string>();
		// No limit: the route then returns every rule.
		const page = await rulesApi.getAll();
		page.data.forEach((rule) => rule.tags.forEach((tag) => ids.add(tag.id)));
		return ids;
	})()
		.then((ids) => {
			cache = ids;
			subscribers.forEach((notify) => notify());
			return ids;
		})
		.catch(() => cache ?? new Set<string>())
		.finally(() => {
			inflight = null;
			if (stale) {
				stale = false;
				void load();
			}
		});
	return inflight;
};

const EMPTY: ReadonlySet<string> = new Set();
const empty = () => EMPTY;
const snapshot = () => cache ?? EMPTY;
const skip = () => () => {};
const subscribe = (notify: () => void) => {
	subscribers.add(notify);
	if (cache == null && !inflight) void load();
	return () => {
		subscribers.delete(notify);
	};
};

/** Ids of every tag a rule applies; empty until the rules have loaded. */
export const useRuledTagIds = (): ReadonlySet<string> => {
	// Reading the tag vocabulary alone doesn't grant access to the saved rule searches.
	const { data } = useSession();
	const allowed =
		data?.user &&
		userCan({ id: data.user.id, role: data.user.role ?? null }, { tag: ['manage'] });

	useRulesChanged(() => {
		if (allowed) void load();
	});

	return useSyncExternalStore(allowed ? subscribe : skip, allowed ? snapshot : empty, empty);
};
