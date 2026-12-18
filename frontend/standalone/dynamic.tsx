// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { lazy, Suspense, type ComponentType, type JSX } from 'react';
export default function dynamic<P extends object>(
	load: () => Promise<ComponentType<P>>,
	options: { ssr?: boolean; loading?: () => JSX.Element } = {},
) {
	const View = lazy(async () => ({ default: await load() }));
	const DynamicView = (props: P) => (
		<Suspense fallback={options.loading?.()}>
			<View {...(props as React.ComponentPropsWithRef<ComponentType<P>>)} />
		</Suspense>
	);
	return DynamicView;
}
