import { useState } from 'react';

import { BackendStatusProvider } from '@/api/backendStatus';

import { EnginesProvider } from './engines';
import { NavigationProvider, useNavigation } from './navigation';
import { Sidebar } from './Sidebar';
import { StatusBar } from './StatusBar';
import { ThemeProvider } from './ThemeProvider';
import { Toolbar } from './Toolbar';
import { Workspace } from './Workspace';

const SIDEBAR_KEY = 'workforge.sidebarCollapsed';

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_KEY) === '1';
  } catch {
    return false;
  }
}

function Shell() {
  const { section } = useNavigation();
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const toggle = () =>
    setCollapsed((c) => {
      try {
        window.localStorage.setItem(SIDEBAR_KEY, c ? '0' : '1');
      } catch {
        /* ignore */
      }
      return !c;
    });

  return (
    <div className="flex h-full flex-col bg-bg text-fg">
      <div className="flex min-h-0 flex-1">
        <Sidebar collapsed={collapsed} onToggle={toggle} />
        <div className="flex min-w-0 flex-1 flex-col">
          <Toolbar section={section} />
          <Workspace section={section} />
        </div>
      </div>
      <StatusBar />
    </div>
  );
}

export function App() {
  return (
    <BackendStatusProvider>
      <ThemeProvider>
        <EnginesProvider>
          <NavigationProvider>
            <Shell />
          </NavigationProvider>
        </EnginesProvider>
      </ThemeProvider>
    </BackendStatusProvider>
  );
}
