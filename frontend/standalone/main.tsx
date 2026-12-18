// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { App } from './App';
import { Login } from './Login';
import { loadSession } from './session';
import { installLocalApi } from '@/api/requests';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { QueryProvider } from '@/contexts/QueryProvider';
import { getStoredAccent, getStoredMode, resolveTheme } from '@/lib/theme';
import '@/app/globals.css';

const root = document.documentElement;
root.dataset.theme = resolveTheme(getStoredMode());
root.style.colorScheme = root.dataset.theme;
root.dataset.accent = getStoredAccent();
const app = createRoot(document.getElementById('root')!);
installLocalApi();
const invite = location.pathname.match(/^\/invite\/([\w-]+)$/);
if (invite) app.render(<Login ticket={invite[1]} />);
else
	loadSession()
		.then((session) =>
			app.render(
				!session ? (
					<Login />
				) : (
					<BrowserRouter>
						<QueryProvider>
							<App session={session} />
						</QueryProvider>
					</BrowserRouter>
				),
			),
		)
		.catch(() =>
			app.render(
				<p role="alert">
					Cannot load the service.{' '}
					<button onClick={() => location.reload()}>Retry</button>
				</p>,
			),
		);
