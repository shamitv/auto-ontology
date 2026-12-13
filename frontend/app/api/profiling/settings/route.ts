// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { withPermission } from '@/auth/with-auth';
import { proxyToBackend } from '@/auth/proxy-backend';

export const GET = withPermission({ semanticCompilation: ['manage'] })((req, { user }) =>
	proxyToBackend(req, { userId: user.id }),
);
export const PUT = withPermission({ semanticCompilation: ['manage'] })((req, { user }) =>
	proxyToBackend(req, { userId: user.id }),
);
