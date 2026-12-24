import {
  BrainCircuit,
  Command,
  Database,
  FolderKanban,
  MessagesSquare,
  Mic2,
  PictureInPicture2,
  PlugZap,
  Radar,
  ScrollText,
  Settings2,
  ShieldCheck,
  Workflow,
} from 'lucide-react';

export const NAV_GROUPS = [
  {
    label: 'Intelligence',
    id: 'intelligence',
    items: [
      {
        id: 'command-center',
        label: 'Command Center',
        short: 'Command',
        icon: Command,
        description:
          'The primary Carvy Core surface for voice, command input and live system awareness.',
        stage: 'Active',
        capabilities: [
          'Carvy Core state visualization',
          'Voice and command input',
          'Live backend event bridge',
          'Quick mission launch',
        ],
      },
      {
        id: 'conversation',
        label: 'AI Conversation',
        short: 'Conversation',
        icon: MessagesSquare,
        description:
          'A focused voice-enabled conversation workspace with tool activity and execution detail.',
        stage: 'Live bridge',
        capabilities: [
          'Streaming responses',
          'Voice capture and playback',
          'Tool activity timeline',
          'Interrupt and stop controls',
        ],
      },
      {
        id: 'mini',
        label: 'Carvy Mini',
        short: 'Mini',
        icon: PictureInPicture2,
        description:
          'Compact orb interface with voice capture for the same live session as Carvy OS.',
        stage: 'Live bridge',
        capabilities: [
          'Shared session with Carvy OS',
          'Voice capture and playback',
          'Compact transcript',
          'Quick text commands',
        ],
      },
      {
        id: 'agent-brain',
        label: 'Agent Brain',
        short: 'Neural map',
        icon: BrainCircuit,
        description:
          'An abstract neural constellation mapped to observable reasoning, planning and execution events.',
        stage: 'Live signals',
        capabilities: [
          'Five intelligence regions',
          'Abstract connection topology',
          'Backend event routing',
          'Interactive region inspection',
        ],
      },
    ],
  },
  {
    label: 'Operations',
    id: 'operations',
    items: [
      {
        id: 'mission-control',
        label: 'Mission Control',
        short: 'Missions',
        icon: Radar,
        description:
          'A read-first operations deck for mission lifecycle, approvals, tool steps and recovery.',
        stage: 'Live telemetry',
        capabilities: [
          'Backend mission registry',
          'Lifecycle gate inspection',
          'Approval queue',
          'Tool execution and recovery history',
        ],
      },
      {
        id: 'agent-workspace',
        label: 'Agent Workspace',
        short: 'Workspace',
        icon: Workflow,
        description:
          'The operating surface where agent plans, artifacts and active workstreams are coordinated.',
        stage: 'Scaffolded',
        capabilities: [
          'Plan inspection',
          'Artifact board',
          'Agent assignment',
          'Execution controls',
        ],
      },
      {
        id: 'activity-logs',
        label: 'Activity Logs',
        short: 'Logs',
        icon: ScrollText,
        description:
          'A verifiable stream of system, permission, task and tool events.',
        stage: 'Live stream',
        capabilities: [
          'Event filtering',
          'Execution history',
          'Error inspection',
          'Audit trail export',
        ],
      },
    ],
  },
  {
    label: 'Intelligence systems',
    id: 'systems',
    items: [
      {
        id: 'memory',
        label: 'Memory Center',
        short: 'Memory',
        icon: Database,
        description:
          'Inspect, search and correct the information Carvy retains beyond the current session.',
        stage: 'Scaffolded',
        capabilities: [
          'Memory search',
          'Category inspection',
          'Edit and delete controls',
          'Privacy boundaries',
        ],
      },
      {
        id: 'integrations',
        label: 'Tools & Integrations',
        short: 'Integrations',
        icon: PlugZap,
        description:
          'Connection health and access controls for browser, GitHub, Notion, files and external tools.',
        stage: 'Scaffolded',
        capabilities: [
          'Connection health',
          'Tool capability map',
          'Access scopes',
          'Connection lifecycle',
        ],
      },
      {
        id: 'voice-studio',
        label: 'Voice Studio',
        short: 'Voice',
        icon: Mic2,
        description:
          'Voice selection, preview and speech controls for Carvy’s spoken interface.',
        stage: 'Scaffolded',
        capabilities: [
          'Voice selection',
          'Audio preview',
          'Speed and stability',
          'Provider settings',
        ],
      },
      {
        id: 'files',
        label: 'Files & Projects',
        short: 'Files',
        icon: FolderKanban,
        description:
          'Approved project files, generated artifacts and workspace references.',
        stage: 'Scaffolded',
        capabilities: [
          'Project browser',
          'Artifact inspection',
          'Approved file access',
          'Output history',
        ],
      },
    ],
  },
  {
    label: 'Governance',
    id: 'governance',
    items: [
      {
        id: 'security',
        label: 'Security & Permissions',
        short: 'Security',
        icon: ShieldCheck,
        description:
          'The independent authorization layer for capabilities, approvals and revocation.',
        stage: 'Scaffolded',
        capabilities: [
          'Permission matrix',
          'Approval requests',
          'Capability scopes',
          'Audit history',
        ],
      },
      {
        id: 'settings',
        label: 'Settings',
        short: 'Settings',
        icon: Settings2,
        description:
          'System configuration for the interface, backend bridge and local preferences.',
        stage: 'Live bridge',
        capabilities: [
          'Environment status',
          'Interface preferences',
          'Keyboard shortcuts',
          'Connection configuration',
        ],
      },
    ],
  },
];

export const NAV_PAGES = NAV_GROUPS.flatMap((group) =>
  group.items.map((item) => ({ ...item, group: group.label })),
);

export const DEFAULT_PAGE_ID = 'command-center';

export function findPage(pageId) {
  return (
    NAV_PAGES.find((page) => page.id === pageId) ??
    NAV_PAGES.find((page) => page.id === DEFAULT_PAGE_ID)
  );
}
