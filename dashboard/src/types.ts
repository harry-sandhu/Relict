export type RecordType =
  | "project"
  | "tool"
  | "component"
  | "skill"
  | "agent"
  | "configuration"
  | "documentation"
  | "multimedia"
  | "external_dependency";

export interface GraphNode {
  id: string;
  label: string;
  type: RecordType;
  path: string | null;
  projectRoot: string | null;
  language: string | null;
  description: string | null;
  scanStatus: string;
  sizeBytes: number | null;
  confidence: string;
}

export interface GraphEdge {
  source: string;
  target: string;
  type: string;
  confidence: "verified" | "inferred" | string;
  evidence: string | null;
}

export interface ScanRunInfo {
  id: number;
  root: string;
  dry_run: number;
  started_at: number;
  finished_at: number | null;
  files_seen: number;
  files_written: number;
  files_skipped: number;
  dirs_excluded: number;
  errors: number;
  notes: string | null;
}

export interface LanguageCount {
  language: string;
  count: number;
}

export interface RelationshipTypeCount {
  type: string;
  count: number;
}

export interface ProjectFileCount {
  label: string;
  id: string;
  count: number;
}

export interface GraphStats {
  total_records: number;
  missing_records: number;
  by_type: Record<string, number>;
  relationships: number;
  last_scan: ScanRunInfo | null;
  top_languages: LanguageCount[];
  relationship_types: RelationshipTypeCount[];
  top_projects_by_files: ProjectFileCount[];
}

export interface GraphData {
  generatedAt: unknown;
  stats: GraphStats;
  nodes: GraphNode[];
  edges: GraphEdge[];
}

// Portfolio mode reads a separate file (./portfolio.json), never ./data.json.
// It only ever contains what the user explicitly curated with
// `relict portfolio add`, already scrubbed of local filesystem paths by
// exporter.export_portfolio -- see docs/USAGE.md.
export interface PortfolioProject {
  id: string;
  name: string;
  tagline: string | null;
  type: string;
  language: string | null;
  url: string | null;
  capabilities: string[];
}

export interface PortfolioData {
  generatedAt: unknown;
  projects: PortfolioProject[];
}

// Validated categorical palette (dataviz skill reference instance), assigned
// in the documented fixed slot order. external_dependency deliberately gets
// no categorical slot -- it's a secondary/"other" entity, rendered muted.
export const TYPE_COLORS: Record<string, { light: string; dark: string }> = {
  project: { light: "#2a78d6", dark: "#3987e5" }, // slot 1, blue
  tool: { light: "#eb6834", dark: "#d95926" }, // slot 2, orange
  skill: { light: "#1baf7a", dark: "#199e70" }, // slot 3, aqua
  agent: { light: "#eda100", dark: "#c98500" }, // slot 4, yellow
  documentation: { light: "#6250d6", dark: "#9085e9" }, // slot 7, violet
  component: { light: "#898781", dark: "#898781" }, // muted, not graphed
  configuration: { light: "#898781", dark: "#898781" }, // muted, not graphed
  multimedia: { light: "#898781", dark: "#898781" }, // muted, not graphed
  external_dependency: { light: "#c3c2b7", dark: "#52514e" }, // muted "other"
};

export const STATUS_COLORS: Record<string, { light: string; dark: string }> = {
  good: { light: "#0ca30c", dark: "#0ca30c" },
  warning: { light: "#fab219", dark: "#fab219" },
  serious: { light: "#ec835a", dark: "#ec835a" },
  critical: { light: "#d03b3b", dark: "#d03b3b" },
};

export function statusForScanStatus(scanStatus: string): keyof typeof STATUS_COLORS | null {
  if (scanStatus === "ok" || scanStatus === "external") return null;
  if (scanStatus === "missing" || scanStatus === "error") return "critical";
  if (scanStatus.startsWith("skipped_sensitive")) return "warning";
  return "serious";
}
