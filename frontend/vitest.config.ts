// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { defineConfig } from 'vitest/config';

// DOM tests use Vite's client pipeline, which must resolve imports before mocks run.
export default defineConfig({
	resolve: { tsconfigPaths: true },
});
