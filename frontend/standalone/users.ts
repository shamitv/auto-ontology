// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { requests } from '@/api/requests';
import type { User, UpdateUserInput } from '@/types/auth';
import type { ResponseWithError } from '@/api/types';

const action = async (result: Promise<ResponseWithError<unknown>>) => {
	const res = await result;
	return { error: res.error ? { message: res.message } : null };
};
export const usersApi = {
	list: async () => {
		const res = await requests.get<{ users: User[] }>('users');
		return {
			users: res.users ?? [],
			error: res.error ? (res.message ?? 'Failed to load users') : null,
		};
	},
	update: (id: string, data: UpdateUserInput) =>
		action(requests.patch('users/' + encodeURIComponent(id), data)),
	remove: (id: string) => action(requests.delete('users/' + encodeURIComponent(id))),
};
