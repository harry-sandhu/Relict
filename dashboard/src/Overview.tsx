import { GraphStats, TYPE_COLORS } from "./types";

interface Props {
  stats: GraphStats;
  mode: "light" | "dark";
  graphNodeCount: number;
}

function compact(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(n);
}

function StatTile({ label, value }: { label: string; value: number }) {
  return (
    <div className="statTile">
      <div className="statValue">{compact(value)}</div>
      <div className="statLabel">{label}</div>
    </div>
  );
}

function RankedBars({
  title,
  items,
  colorFor,
}: {
  title: string;
  items: { label: string; value: number; key: string }[];
  colorFor: (key: string) => string;
}) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <div className="barChart">
      <h4>{title}</h4>
      {items.map((item) => (
        <div className="barRow" key={item.key}>
          <span className="barLabel" title={item.label}>
            {item.label}
          </span>
          <span className="barTrack">
            <span
              className="barFill"
              style={{ width: `${Math.max(3, (item.value / max) * 100)}%`, background: colorFor(item.key) }}
            />
          </span>
          <span className="barValue">{compact(item.value)}</span>
        </div>
      ))}
    </div>
  );
}

const TYPE_ORDER = ["project", "tool", "skill", "agent", "documentation", "component", "configuration", "multimedia"];

export default function Overview({ stats, mode, graphNodeCount }: Props) {
  const typeItems = TYPE_ORDER.filter((t) => stats.by_type[t]).map((t) => ({
    key: t,
    label: t,
    value: stats.by_type[t],
  }));
  const langItems = (stats.top_languages ?? []).slice(0, 8).map((l) => ({
    key: l.language,
    label: l.language,
    value: l.count,
  }));

  return (
    <section className="overview">
      <div className="statRow">
        <StatTile label="projects" value={stats.by_type.project ?? 0} />
        <StatTile label="tools" value={stats.by_type.tool ?? 0} />
        <StatTile label="skills" value={stats.by_type.skill ?? 0} />
        <StatTile label="agents" value={stats.by_type.agent ?? 0} />
        <StatTile label="files indexed" value={stats.total_records} />
        <StatTile label="relationships" value={stats.relationships} />
      </div>
      <div className="chartRow">
        <RankedBars
          title="Record types (whole index)"
          items={typeItems}
          colorFor={(k) => TYPE_COLORS[k]?.[mode] ?? "#898781"}
        />
        {langItems.length > 0 && (
          <RankedBars title="Top languages" items={langItems} colorFor={() => TYPE_COLORS.project[mode]} />
        )}
      </div>
      <div className="chartRow">
        {stats.top_projects_by_files?.length > 0 && (
          <RankedBars
            title="Biggest projects (by file count)"
            items={stats.top_projects_by_files.map((p) => ({ key: p.id, label: p.label, value: p.count }))}
            colorFor={() => TYPE_COLORS.project[mode]}
          />
        )}
        {stats.relationship_types?.length > 0 && (
          <RankedBars
            title="Relationship types"
            items={stats.relationship_types.map((r) => ({
              key: r.type,
              label: r.type.replace(/_/g, " "),
              value: r.count,
            }))}
            colorFor={() => TYPE_COLORS.documentation[mode]}
          />
        )}
      </div>
      <p className="overviewNote">
        {graphNodeCount.toLocaleString()} architecture-level nodes shown on the map below, out of{" "}
        {stats.total_records.toLocaleString()} indexed files/entries total.
      </p>
    </section>
  );
}
