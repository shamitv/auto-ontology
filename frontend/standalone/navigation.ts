// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { useLocation, useNavigate, useSearchParams as useParams } from 'react-router-dom';
import { useMemo } from 'react';

export const usePathname = () => useLocation().pathname;
export const useSearchParams = () => useParams()[0];
export const useRouter = () => {
	const go = useNavigate();
	return useMemo(
		() => ({
			push: (target: string) => go(target),
			replace: (target: string) => go(target, { replace: true }),
			back: () => go(-1),
			refresh: () => window.location.reload(),
		}),
		[go],
	);
};
