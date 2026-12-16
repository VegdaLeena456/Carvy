import { useEffect, useMemo, useRef, useState } from 'react';
import { CornerDownLeft, Search, X } from 'lucide-react';
import { NAV_PAGES } from '../data/navigation';
import { IconButton } from './ui';

export default function CommandPalette({ open, onClose, onNavigate }) {
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef(null);

  const results = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return NAV_PAGES;
    return NAV_PAGES.filter((page) =>
      [page.label, page.short, page.group, page.description]
        .join(' ')
        .toLowerCase()
        .includes(needle),
    );
  }, [query]);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setActiveIndex(0);
    const timer = window.setTimeout(() => inputRef.current?.focus(), 20);
    return () => window.clearTimeout(timer);
  }, [open]);

  useEffect(() => {
    if (activeIndex >= results.length) {
      setActiveIndex(Math.max(0, results.length - 1));
    }
  }, [activeIndex, results.length]);

  if (!open) return null;

  const choose = (page) => {
    if (!page) return;
    onNavigate(page.id);
    onClose();
  };

  const onKeyDown = (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      onClose();
      return;
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActiveIndex((index) => (results.length ? (index + 1) % results.length : 0));
      return;
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActiveIndex((index) =>
        results.length ? (index - 1 + results.length) % results.length : 0,
      );
      return;
    }
    if (event.key === 'Enter') {
      event.preventDefault();
      choose(results[activeIndex]);
    }
  };

  return (
    <div className="palette-backdrop" onMouseDown={onClose}>
      <div
        className="command-palette"
        role="dialog"
        aria-modal="true"
        aria-labelledby="palette-title"
        onMouseDown={(event) => event.stopPropagation()}
        onKeyDown={onKeyDown}
      >
        <div className="palette-head">
          <Search size={18} aria-hidden="true" />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search modules, surfaces and systems…"
            aria-label="Search Carvy OS modules"
            aria-controls="palette-results"
            aria-activedescendant={
              results[activeIndex] ? `palette-${results[activeIndex].id}` : undefined
            }
          />
          <IconButton label="Close command palette" onClick={onClose}>
            <X size={17} />
          </IconButton>
        </div>

        <div className="palette-meta">
          <span id="palette-title">Module navigator</span>
          <span>{results.length} destinations</span>
        </div>

        <div className="palette-results" id="palette-results" role="listbox">
          {results.length ? (
            results.map((page, index) => {
              const Icon = page.icon;
              return (
                <button
                  key={page.id}
                  id={`palette-${page.id}`}
                  type="button"
                  role="option"
                  aria-selected={index === activeIndex}
                  className={`palette-result ${index === activeIndex ? 'is-active' : ''}`}
                  onMouseEnter={() => setActiveIndex(index)}
                  onClick={() => choose(page)}
                >
                  <span className="palette-result-icon">
                    <Icon size={18} strokeWidth={1.7} />
                  </span>
                  <span className="palette-result-copy">
                    <strong>{page.label}</strong>
                    <small>
                      {page.group} · {page.description}
                    </small>
                  </span>
                  <span className="palette-result-stage">{page.stage}</span>
                </button>
              );
            })
          ) : (
            <div className="palette-empty">
              No module matches “{query.trim()}”.
            </div>
          )}
        </div>

        <div className="palette-foot">
          <span>
            <kbd>↑</kbd>
            <kbd>↓</kbd> Navigate
          </span>
          <span>
            <kbd>
              <CornerDownLeft size={12} />
            </kbd>
            Open
          </span>
          <span>
            <kbd>Esc</kbd> Close
          </span>
        </div>
      </div>
    </div>
  );
}
