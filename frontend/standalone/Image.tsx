// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import type { ComponentProps } from 'react';
const Image = ({
	priority,
	fill,
	unoptimized,
	alt,
	...props
}: ComponentProps<'img'> & { priority?: boolean; fill?: boolean; unoptimized?: boolean }) => {
	void unoptimized;
	// Standalone resources are already served locally without an image proxy.
	return (
		// eslint-disable-next-line @next/next/no-img-element
		<img
			{...props}
			alt={alt ?? ''}
			loading={priority ? 'eager' : props.loading}
			className={(props.className ?? '') + (fill ? ' absolute inset-0 size-full' : '')}
		/>
	);
};
export default Image;
