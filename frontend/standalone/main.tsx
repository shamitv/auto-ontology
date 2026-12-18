// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { QueryProvider } from '@/contexts/QueryProvider';
import { getStoredAccent, getStoredMode, resolveTheme } from '@/lib/theme';
import '@/app/globals.css';

const root = document.documentElement;
root.dataset.theme = resolveTheme(getStoredMode());
root.style.colorScheme = root.dataset.theme;
root.dataset.accent = getStoredAccent();
createRoot(document.getElementById('root')!).render(
	<BrowserRouter>
		<QueryProvider>
			<main>Auto Ontology</main>
		</QueryProvider>
	</BrowserRouter>,
);
