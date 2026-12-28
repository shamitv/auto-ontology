// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

// The standalone browser uses a local session. Keep the Next.js server's
// token generator out of the Vite bundle, even in a dynamic import.
export function buildGatewayHeaders(): never {
	throw new Error('Gateway credentials are unavailable in the standalone browser');
}
