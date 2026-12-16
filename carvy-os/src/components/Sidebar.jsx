import { ChevronRight, X } from 'lucide-react';
import { NAV_GROUPS } from '../data/navigation';
import { IconButton } from './ui';

export default function Sidebar({
  pageId,
  onNavigate,
  collapsed,
  mobileOpen,
  onCloseMobile,
}) {
  return (
    <aside
      className={`sidebar ${collapsed ? 'is-collapsed' : ''} ${
        mobileOpen ? 'is-mobile-open' : ''
      }`}
      aria-label="Primary navigation"
    >
      <div className="sidebar-brand">
        <span className="brand-mark" aria-hidden="true">
          <span className="brand-mark-core" />
        </span>
        <span className="brand-copy">
          <strong>CARVY</strong>
          <span>Operating System</span>
        </span>
        <IconButton
          label="Close navigation"
          className="sidebar-mobile-close"
          onClick={onCloseMobile}
        >
          <X size={18} />
        </IconButton>
      </div>

      <nav className="sidebar-nav">
        {NAV_GROUPS.map((group) => (
          <div className="nav-group" key={group.id}>
            <div className="nav-group-label">{group.label}</div>
            {group.items.map((item) => {
              const Icon = item.icon;
              const active = item.id === pageId;
              return (
                <button
                  key={item.id}
                  type="button"
                  className={`nav-item ${active ? 'is-active' : ''}`}
                  aria-current={active ? 'page' : undefined}
                  title={collapsed ? item.label : undefined}
                  onClick={() => {
                    onNavigate(item.id);
                    onCloseMobile();
                  }}
                >
                  <span className="nav-icon">
                    <Icon size={19} strokeWidth={1.7} />
                  </span>
                  <span className="nav-label">{item.label}</span>
                  <ChevronRight className="nav-chevron" size={15} aria-hidden="true" />
                </button>
              );
            })}
          </div>
        ))}
      </nav>

      <div className="sidebar-footer">
        <div className="sidebar-status">
          <span className="status-led" aria-hidden="true" />
          <span>
            <strong>Local shell</strong>
            <small>Bridge: AI Conversation</small>
          </span>
        </div>
        <div className="sidebar-stage">FOUNDATION · 05</div>
      </div>
    </aside>
  );
}
