import { useCallback, useEffect, useState } from 'react';
import { DEFAULT_PAGE_ID, NAV_PAGES } from '../data/navigation';

const VALID_IDS = new Set(NAV_PAGES.map((page) => page.id));

function pageFromHash() {
  const raw = window.location.hash.replace(/^#\/?/, '').trim();
  return VALID_IDS.has(raw) ? raw : DEFAULT_PAGE_ID;
}

export function useHashRoute() {
  const [pageId, setPageId] = useState(pageFromHash);

  useEffect(() => {
    const onHashChange = () => setPageId(pageFromHash());
    window.addEventListener('hashchange', onHashChange);
    if (!window.location.hash) {
      window.history.replaceState(null, '', `#/${DEFAULT_PAGE_ID}`);
    }
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const navigate = useCallback((nextId) => {
    const safeId = VALID_IDS.has(nextId) ? nextId : DEFAULT_PAGE_ID;
    if (window.location.hash !== `#/${safeId}`) {
      window.location.hash = `/${safeId}`;
    }
    setPageId(safeId);
  }, []);

  return { pageId, navigate };
}
