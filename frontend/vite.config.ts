// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { resolve } from 'node:path';
import { defineConfig } from 'vite';
import svgr from 'vite-plugin-svgr';

export default defineConfig({
	envDir: false,
	plugins: [
		svgr({ include: '**/*.svg', svgrOptions: { svgo: false } }),
		{
			name: 'browser-only',
			generateBundle() {
				for (const id of this.getModuleIds()) {
					if (
						/\/node_modules\/(next|better-auth|@prisma|@better-auth)\/|\/lib\/server\/|\/app\/api\//.test(
							id,
						)
					)
						this.error('Server dependency in browser build: ' + id);
				}
			},
		},
	],
	resolve: {
		alias: {
			'@/lib/server/gatewayAuth': resolve('standalone/gatewayAuth.ts'),
			'@/api/users': resolve('standalone/users.ts'),
			'@/auth/auth-client': resolve('standalone/session.ts'),
			'@/auth/permissions': resolve('standalone/session.ts'),
			'next/link': resolve('standalone/Link.tsx'),
			'next/navigation': resolve('standalone/navigation.ts'),
			'next/image': resolve('standalone/Image.tsx'),
			'next/dynamic': resolve('standalone/dynamic.tsx'),
			'@': resolve('.'),
		},
	},
	build: {
		outDir: 'out',
		license: { fileName: 'third-party-licenses.json' },
		sourcemap: false,
		manifest: true,
	},
});
