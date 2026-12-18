<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Rebuild the packaged browser

Extract the archive to a fresh directory and enter its top-level directory.
Use Node.js 24.23.0 and pnpm 10.34.3 on Linux x86-64.

```sh
pnpm install --frozen-lockfile --ignore-scripts
pnpm run build:standalone
```

The static files are in `out/`. Exclude the private Vite metadata in
`out/.vite/` when comparing files with the hashes in the companion
`manifest.json`. This build uses the browser entry and shared components.
The legacy database generator and Next.js server are unnecessary.
