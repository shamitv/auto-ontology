// SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
// SPDX-License-Identifier: Apache-2.0

import { Link } from 'react-router-dom';
import type { ComponentProps } from 'react';
type Props = Omit<ComponentProps<'a'>, 'href'> & {
	href: string;
	prefetch?: boolean;
	scroll?: boolean;
	replace?: boolean;
};
const BrowserLink = ({ href, prefetch, scroll, ...props }: Props) => {
	void prefetch;
	return <Link to={href} preventScrollReset={scroll === false} {...props} />;
};
export default BrowserLink;
