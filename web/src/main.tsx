// One app, its pages picked by the address (WEB-11): "/" the dashboard, "/chat#<id>" a session's
// conversation, "/panel#<id>/<side>" one of its panels and "/page#<id>/<plugin>/<page>[/<arg>]" a
// plugin's page for it, each in a tab of its own. drivers/web/api/pages.py serves the same
// index.html for each.
import { lazy, StrictMode, Suspense, type ComponentType } from 'react';
import { createRoot } from 'react-dom/client';
import Dashboard from './pages/Dashboard';
import './styles/base.css';
import './styles/dashboard.css';
import './styles/settings.css';
import './styles/chat.css';

// A session's page brings what only it needs (its markdown and diffs), loaded only where there is
// one. The styles of both come with the app, so a page is laid out and in its colours from its
// first paint.
const PAGES: Record<string, ComponentType> = {
  '/': Dashboard,
  '/chat': lazy(() => import('./pages/Chat')),
  '/panel': lazy(() => import('./pages/Panel')),
  '/page': lazy(() => import('./pages/PluginPage')),
};
const Page = PAGES[location.pathname] ?? PAGES['/']!;

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Suspense>
      <Page />
    </Suspense>
  </StrictMode>,
);
