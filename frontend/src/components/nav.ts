export interface NavItem {
  label: string;
  path: string;
  /** Milestone that delivers the page; undefined means it is live now. */
  milestone?: number;
}

export const NAV: NavItem[] = [
  { label: 'Overview', path: '/' },
  { label: 'Projects', path: '/projects' },
  { label: 'Repository Explorer', path: '/explorer', milestone: 2 },
  { label: 'Analysis Jobs', path: '/jobs' },
  { label: 'Vulnerability Findings', path: '/findings', milestone: 3 },
  { label: 'AI Research History', path: '/ai-research', milestone: 4 },
  { label: 'Validation Results', path: '/validation', milestone: 5 },
  { label: 'Vulnerability Intelligence', path: '/intelligence', milestone: 6 },
  { label: 'CVE & Disclosure', path: '/disclosure', milestone: 7 },
  { label: 'GPU Monitoring', path: '/gpus', milestone: 4 },
  { label: 'Model Management', path: '/models', milestone: 4 },
  { label: 'System Settings', path: '/settings', milestone: 2 },
];
