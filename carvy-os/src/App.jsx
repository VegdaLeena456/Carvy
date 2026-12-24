import { useEffect, useState } from 'react';
import ActivityLogs from './components/ActivityLogs';
import ActivityRail from './components/ActivityRail';
import AgentBrain from './components/AgentBrain';
import CarvyMini from './components/CarvyMini';
import CommandCenter from './components/CommandCenter';
import CommandDock from './components/CommandDock';
import CommandPalette from './components/CommandPalette';
import ConversationWorkspace from './components/ConversationWorkspace';
import MissionControl from './components/MissionControl';
import ModuleScaffold from './components/ModuleScaffold';
import SettingsWorkspace from './components/SettingsWorkspace';
import Sidebar from './components/Sidebar';
import TopBar from './components/TopBar';
import { findPage } from './data/navigation';
import { CarvyBridgeContext } from './hooks/CarvyBridgeContext';
import { useConversationBridge } from './hooks/useConversationBridge';
import { useHashRoute } from './hooks/useHashRoute';

function readSidebarPreference() {
  try {
    return localStorage.getItem('carvy-os-sidebar') === 'collapsed';
  } catch {
    return false;
  }
}

export default function App() {
  const { pageId, navigate } = useHashRoute();
  const bridge = useConversationBridge();
  const [sidebarCollapsed, setSidebarCollapsed] = useState(readSidebarPreference);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const page = findPage(pageId);

  useEffect(() => {
    document.title = `Carvy OS · ${page.label}`;
    setMobileNavOpen(false);
  }, [page.label]);

  useEffect(() => {
    try {
      localStorage.setItem(
        'carvy-os-sidebar',
        sidebarCollapsed ? 'collapsed' : 'expanded',
      );
    } catch {
      // Local preferences are optional.
    }
  }, [sidebarCollapsed]);

  useEffect(() => {
    const onKeyDown = (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  useEffect(() => {
    document.body.classList.toggle('nav-open', mobileNavOpen);
    return () => document.body.classList.remove('nav-open');
  }, [mobileNavOpen]);

  const openMini = () => {
    const url = `${window.location.origin}${window.location.pathname}#/mini`;
    const popup = window.open(
      url,
      'carvy-mini',
      'popup=yes,width=470,height=780',
    );
    if (!popup) navigate('mini');
  };

  if (pageId === 'mini') {
    return (
      <CarvyBridgeContext.Provider value={bridge}>
        <CarvyMini onNavigate={navigate} />
      </CarvyBridgeContext.Provider>
    );
  }

  return (
    <CarvyBridgeContext.Provider value={bridge}>
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>

      <div className="ambient-layer" aria-hidden="true">
        <span className="ambient-glow glow-one" />
        <span className="ambient-glow glow-two" />
        <span className="ambient-grid" />
        <span className="ambient-scan" />
      </div>

      <div
        className={`os-shell ${sidebarCollapsed ? 'is-sidebar-collapsed' : ''}`}
      >
        <Sidebar
          pageId={pageId}
          onNavigate={navigate}
          collapsed={sidebarCollapsed}
          mobileOpen={mobileNavOpen}
          onCloseMobile={() => setMobileNavOpen(false)}
        />

        {mobileNavOpen ? (
          <button
            type="button"
            className="sidebar-backdrop"
            aria-label="Close navigation"
            onClick={() => setMobileNavOpen(false)}
          />
        ) : null}

        <div className="os-main">
          <TopBar
            page={page}
            collapsed={sidebarCollapsed}
            onToggleSidebar={() => setSidebarCollapsed((value) => !value)}
            onOpenMobile={() => setMobileNavOpen(true)}
            onOpenPalette={() => setPaletteOpen(true)}
            onOpenMini={openMini}
          />

          <main className="workspace" id="main-content" tabIndex="-1">
            <div className="sr-only" aria-live="polite">
              {page.label} opened
            </div>
            {page.id === 'command-center' ? (
              <CommandCenter key={page.id} onNavigate={navigate} />
            ) : page.id === 'conversation' ? (
              <ConversationWorkspace key={page.id} onNavigate={navigate} />
            ) : page.id === 'mission-control' ? (
              <MissionControl key={page.id} onNavigate={navigate} />
            ) : page.id === 'agent-brain' ? (
              <AgentBrain key={page.id} onNavigate={navigate} />
            ) : page.id === 'activity-logs' ? (
              <ActivityLogs key={page.id} onNavigate={navigate} />
            ) : page.id === 'settings' ? (
              <SettingsWorkspace key={page.id} onNavigate={navigate} />
            ) : (
              <ModuleScaffold key={page.id} page={page} onNavigate={navigate} />
            )}
          </main>

          {page.id !== 'conversation' ? (
            <div className="os-sticky-dock">
              <CommandDock onNavigate={navigate} />
            </div>
          ) : null}
        </div>

        <ActivityRail onNavigate={navigate} />
      </div>

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onNavigate={navigate}
      />
    </CarvyBridgeContext.Provider>
  );
}
