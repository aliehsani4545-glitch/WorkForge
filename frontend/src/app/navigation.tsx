/** Typed in-app navigation state (no URL routing: the app is served from file://). */
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';

import { DEFAULT_SECTION, type SectionId } from './sections';

export interface NavParams {
  /** Project to select when opening the Projects section. */
  projectId?: string;
}

interface NavigationValue {
  section: SectionId;
  params: NavParams;
  navigate: (section: SectionId, params?: NavParams) => void;
}

const NavigationContext = createContext<NavigationValue | null>(null);

export function NavigationProvider({ children, initial = DEFAULT_SECTION }: { children: ReactNode; initial?: SectionId }) {
  const [state, setState] = useState<{ section: SectionId; params: NavParams }>({ section: initial, params: {} });
  const navigate = useCallback((section: SectionId, params: NavParams = {}) => setState({ section, params }), []);
  const value = useMemo(() => ({ ...state, navigate }), [state, navigate]);
  return <NavigationContext.Provider value={value}>{children}</NavigationContext.Provider>;
}

export function useNavigation(): NavigationValue {
  const ctx = useContext(NavigationContext);
  if (!ctx) throw new Error('useNavigation must be used inside NavigationProvider');
  return ctx;
}
