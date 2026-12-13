// SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
// All rights reserved.
// SPDX-License-Identifier: Apache-2.0

import { requireAdmin } from '@/auth/auth-guards';
import { ProfilingSettingsForm } from './ProfilingSettingsForm';

const ProfilingSettingsPage = async () => {
	await requireAdmin();
	return <ProfilingSettingsForm />;
};
export default ProfilingSettingsPage;
