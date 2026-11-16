import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { App } from './app/App';
import { applyTheme, readCachedTheme } from './app/theme';
import './styles/index.css';

// Apply the cached theme before the first paint (inline scripts are blocked by the CSP).
applyTheme(readCachedTheme());

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
