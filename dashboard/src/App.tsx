import { useEffect, useMemo, useRef, useState } from "react";
import GraphView, { GraphViewHandle } from "./GraphView";
import Overview from "./Overview";
import JumpCombobox from "./JumpCombobox";
import RelictMark from "./RelictMark";
import Splash from "./Splash";
import { useTheme } from "./useTheme";
import { GraphData, GraphNode, PortfolioData, STATUS_COLORS, TYPE_COLORS, statusForScanStatus } from "./types";
import "./styles.css";

const ALL_TYPES = Object.keys(TYPE_COLORS);
const DEGREE_STEPS = [0, 2, 5, 10, 20];
const THEME_ICON: Record<string, string> = { system: "◑", light: "☀", dark: "☽" };

function fmtSize(n: number | null): string {
  if (n == null) return "-";
  const units = ["B", "KB", "MB", "GB"];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(i === 0 ? 0 : 1)}${units[i]}`;
}

function buildAdjacency(data: GraphData): Map<string, Set<string>> {
  const idx = new Map<string, Set<string>>();
  for (const e of data.edges) {
    if (!idx.has(e.source)) idx.set(e.source, new Set());
    if (!idx.has(e.target)) idx.set(e.target, new Set());
    idx.get(e.source)!.add(e.target);
    idx.get(e.target)!.add(e.source);
  }
  return idx;
}

function bfsSubgraph(data: GraphData, adjacency: Map<string, Set<string>>, focusId: string, hops: number): GraphData {
  let frontier = new Set([focusId]);
  const visited = new Set([focusId]);
  for (let h = 0; h < hops; h++) {
    const next = new Set<string>();
    for (const id of frontier) {
      for (const nb of adjacency.get(id) ?? []) {
        if (!visited.has(nb)) {
          next.add(nb);
          visited.add(nb);
        }
      }
    }
    frontier = next;
  }
  return {
    ...data,
    nodes: data.nodes.filter((n) => visited.has(n.id)),
    edges: data.edges.filter((e) => visited.has(e.source) && visited.has(e.target)),
  };
}

function readUrlState(): { focus: string | null; hops: 1 | 2 } {
  const params = new URLSearchParams(window.location.search);
  const focus = params.get("focus");
  const hops = params.get("hops") === "2" ? 2 : 1;
  return { focus, hops };
}

function PortfolioView({ data, fetchFailed }: { data: PortfolioData | null; fetchFailed: boolean }) {
  if (fetchFailed || !data) {
    return (
      <div className="portfolioShell">
        <div className="portfolioEmpty">
          <h2>Portfolio is empty</h2>
          <p>
            Nothing has been curated yet. Run <code>relict portfolio add &lt;id-or-path&gt;</code> for each
            project you want to show here, then <code>relict portfolio export</code> to refresh this view.
          </p>
          <p className="scopeNote">
            This is a separate, opt-in list: nothing from the private index below appears here automatically.
          </p>
        </div>
      </div>
    );
  }
  if (data.projects.length === 0) {
    return (
      <div className="portfolioShell">
        <div className="portfolioEmpty">
          <h2>Portfolio is empty</h2>
          <p>
            Run <code>relict portfolio add &lt;id-or-path&gt;</code> to curate projects here, then{" "}
            <code>relict portfolio export</code> to refresh this view.
          </p>
        </div>
      </div>
    );
  }
  return (
    <div className="portfolioShell">
      <div className="portfolioGrid">
        {data.projects.map((p) => (
          <article key={p.id} className="portfolioCard">
            <div className="portfolioCardHead">
              <span className="dot" style={{ background: TYPE_COLORS[p.type]?.light ?? TYPE_COLORS.project.light }} />
              <h3>{p.name}</h3>
            </div>
            {p.tagline && <p className="portfolioTagline">{p.tagline}</p>}
            <div className="portfolioMeta">
              {p.language && <span className="portfolioBadge">{p.language}</span>}
              <span className="portfolioBadge muted">{p.type}</span>
            </div>
            {p.url && (
              <a className="portfolioLink" href={p.url} target="_blank" rel="noreferrer">
                View project →
              </a>
            )}
          </article>
        ))}
      </div>
    </div>
  );
}

export default function App() {
  const [data, setData] = useState<GraphData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [visibleTypes, setVisibleTypes] = useState<Set<string>>(new Set(ALL_TYPES));
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [statsOpen, setStatsOpen] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [filterTab, setFilterTab] = useState<"browse" | "types" | "connectivity" | "legend">("browse");
  const [minDegree, setMinDegree] = useState(0);
  const [orphansOnly, setOrphansOnly] = useState(false);
  const [viewStack, setViewStack] = useState<string[]>([]);
  const [portfolioMode, setPortfolioMode] = useState(false);
  const [portfolio, setPortfolio] = useState<PortfolioData | null>(null);
  const [portfolioFetchFailed, setPortfolioFetchFailed] = useState(false);
  const portfolioFetchedRef = useRef(false);
  // Captured once, synchronously, before any effect runs -- the write-effect
  // below (which syncs viewStack -> URL) fires on the very first mount with
  // the empty default state and will otherwise wipe this query string via
  // replaceState before the data-loaded restore effect ever gets to read it.
  const initialUrlStateRef = useRef(readUrlState());
  const [hopDepth, setHopDepth] = useState<1 | 2>(() => initialUrlStateRef.current.hops);
  const [announcement, setAnnouncement] = useState("");
  const { mode, choice, cycleTheme } = useTheme();
  const searchRef = useRef<HTMLInputElement | null>(null);
  const graphRef = useRef<GraphViewHandle | null>(null);
  const urlAppliedRef = useRef(false);

  useEffect(() => {
    fetch("./data.json")
      .then((r) => {
        if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
        return r.json();
      })
      .then(setData)
      .catch((e) => setError(String(e)));
  }, []);

  // Portfolio mode reads a wholly separate file from the private graph's
  // data.json, fetched lazily the first time the toggle is opened rather
  // than always, so a plain `relict map` session never even requests it.
  useEffect(() => {
    if (!portfolioMode || portfolioFetchedRef.current) return;
    portfolioFetchedRef.current = true;
    fetch("./portfolio.json")
      .then((r) => {
        if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
        return r.json();
      })
      .then(setPortfolio)
      .catch(() => setPortfolioFetchFailed(true));
  }, [portfolioMode]);

  // Deep-linking: a URL like ?focus=<id>&hops=2 restores that exact local
  // view on load, so a link to "what depends on react" is actually
  // shareable instead of always landing back on the full map.
  useEffect(() => {
    if (!data || urlAppliedRef.current) return;
    urlAppliedRef.current = true;
    const { focus } = initialUrlStateRef.current;
    if (focus && data.nodes.some((n) => n.id === focus)) {
      setSelected(data.nodes.find((n) => n.id === focus) ?? null);
      setViewStack([focus]);
    }
  }, [data]);

  useEffect(() => {
    if (!urlAppliedRef.current) return; // don't touch the URL before the restore attempt above has run
    const params = new URLSearchParams(window.location.search);
    if (viewStack.length) {
      params.set("focus", viewStack[viewStack.length - 1]);
      params.set("hops", String(hopDepth));
    } else {
      params.delete("focus");
      params.delete("hops");
    }
    const qs = params.toString();
    const url = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
    window.history.replaceState(null, "", url);
  }, [viewStack, hopDepth]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "/" && document.activeElement !== searchRef.current) {
        e.preventDefault();
        searchRef.current?.focus();
      } else if (e.key === "Escape") {
        if (selected) setSelected(null);
        else if (viewStack.length) {
          setViewStack([]);
          graphRef.current?.resetView();
        } else setQuery("");
        (document.activeElement as HTMLElement)?.blur?.();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, viewStack]);

  const adjacency = useMemo(() => (data ? buildAdjacency(data) : new Map()), [data]);

  // The graph data passed to GraphView never changes when navigating -- the
  // full map stays loaded and rendered the whole time. "Entering a local
  // view" is purely a camera move (focusOnNodes) plus dimming everything
  // outside the cluster, computed here just to know WHICH ids to fly the
  // camera to and how many are in it for the breadcrumb label.
  const focusClusterIds = useMemo(() => {
    if (!data || viewStack.length === 0) return null;
    return bfsSubgraph(data, adjacency, viewStack[viewStack.length - 1], hopDepth).nodes.map((n) => n.id);
  }, [data, adjacency, viewStack, hopDepth]);

  useEffect(() => {
    if (!focusClusterIds) return;
    graphRef.current?.focusOnNodes(focusClusterIds, 650);
  }, [focusClusterIds]);

  // Nodes sharing a label need a disambiguating hint (e.g. the same vendored
  // package name appearing in several unrelated projects) -- computed once
  // against the full index, not the current scope.
  const dupLabels = useMemo(() => {
    if (!data) return new Set<string>();
    const counts = new Map<string, number>();
    for (const n of data.nodes) counts.set(n.label, (counts.get(n.label) ?? 0) + 1);
    return new Set([...counts].filter(([, c]) => c > 1).map(([l]) => l));
  }, [data]);

  function disambiguatedLabel(n: GraphNode): string {
    if (!dupLabels.has(n.label)) return n.label;
    const base = n.projectRoot ?? n.path ?? "";
    const parent = base.split("/").filter(Boolean).slice(-2, -1)[0];
    return parent ? `${n.label} (${parent})` : n.label;
  }

  function announceSelection(n: GraphNode) {
    const rels = data?.edges.filter((e) => e.source === n.id || e.target === n.id).length ?? 0;
    setAnnouncement(`${disambiguatedLabel(n)}, ${n.type}, ${rels} relationship${rels === 1 ? "" : "s"}`);
  }

  function selectNode(n: GraphNode | null) {
    setSelected(n);
    if (n) announceSelection(n);
  }

  // Navigation only ever touches `viewStack` (+ `selected`); the effect above
  // reacts to that by flying the camera to the new cluster. d3's zoom
  // transition uses interpolateZoom by default, which pulls back and glides
  // across before diving into a target that's far from the current view --
  // so switching between two focused nodes naturally reads as zoom-out/
  // zoom-in without any manual two-phase choreography here.
  function enterLocalView(nodeId: string) {
    const n = data?.nodes.find((x) => x.id === nodeId) ?? null;
    if (n) selectNode(n);
    setViewStack((prev) => [...prev, nodeId]);
  }
  function jumpTo(nodeId: string) {
    if (!nodeId || !data) return;
    const node = data.nodes.find((n) => n.id === nodeId);
    if (!node) return;
    selectNode(node);
    setViewStack([nodeId]);
  }
  function goHome() {
    setViewStack([]);
    graphRef.current?.resetView();
  }
  function goToCrumb(index: number) {
    setViewStack((prev) => prev.slice(0, index + 1));
  }
  function goBack() {
    const next = viewStack.slice(0, -1);
    setViewStack(next);
    if (next.length === 0) graphRef.current?.resetView();
  }

  function openStats() {
    setStatsOpen(true);
    setFiltersOpen(false);
  }
  function openFilters() {
    setFiltersOpen(true);
    setStatsOpen(false);
  }

  const highlightIds = useMemo(() => {
    if (!data || !query.trim()) return null;
    const q = query.toLowerCase();
    const ids = new Set<string>();
    for (const n of data.nodes) {
      if (
        n.label?.toLowerCase().includes(q) ||
        n.path?.toLowerCase().includes(q) ||
        n.description?.toLowerCase().includes(q) ||
        n.language?.toLowerCase().includes(q)
      ) {
        ids.add(n.id);
      }
    }
    return ids;
  }, [data, query]);

  const matchList = useMemo(() => {
    if (!data || !highlightIds) return [];
    return data.nodes.filter((n) => highlightIds.has(n.id)).slice(0, 50);
  }, [data, highlightIds]);

  const nodeCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    if (data) for (const n of data.nodes) counts[n.type] = (counts[n.type] ?? 0) + 1;
    return counts;
  }, [data]);

  // Live counts per connectivity preset, so "5+" isn't a guess about how
  // much it'll actually cut.
  const degreeCounts = useMemo(() => {
    if (!data) return new Map<number, number>();
    const degree = new Map<string, number>();
    for (const e of data.edges) {
      degree.set(e.source, (degree.get(e.source) ?? 0) + 1);
      degree.set(e.target, (degree.get(e.target) ?? 0) + 1);
    }
    const out = new Map<number, number>();
    for (const step of DEGREE_STEPS) {
      let c = 0;
      for (const n of data.nodes) if ((degree.get(n.id) ?? 0) >= step) c++;
      out.set(step, c);
    }
    let orphans = 0;
    for (const n of data.nodes) if (!degree.get(n.id)) orphans++;
    out.set(-1, orphans);
    return out;
  }, [data]);

  function toggleType(t: string) {
    setVisibleTypes((prev) => {
      const next = new Set(prev);
      if (next.has(t)) next.delete(t);
      else next.add(t);
      return next;
    });
  }

  function soloType(t: string) {
    setVisibleTypes((prev) => (prev.size === 1 && prev.has(t) ? new Set(ALL_TYPES) : new Set([t])));
  }

  const jumpGroups = useMemo(() => {
    if (!data) return [];
    const order = ["project", "tool", "skill", "agent", "documentation", "external_dependency"];
    const byType = new Map<string, GraphNode[]>();
    for (const n of data.nodes) {
      if (!byType.has(n.type)) byType.set(n.type, []);
      byType.get(n.type)!.push(n);
    }
    return order
      .filter((t) => byType.has(t))
      .map((t) => ({
        type: t,
        nodes: [...byType.get(t)!].sort((a, b) => a.label.localeCompare(b.label)),
      }));
  }, [data]);

  const relatedEdges = useMemo(() => {
    if (!data || !selected) return [];
    return data.edges.filter((e) => e.source === selected.id || e.target === selected.id);
  }, [data, selected]);

  const activeFilterCount =
    (visibleTypes.size < ALL_TYPES.length ? 1 : 0) + (minDegree > 0 ? 1 : 0) + (orphansOnly ? 1 : 0);

  if (error) {
    return <Splash error={error} />;
  }
  if (!data) {
    return <Splash />;
  }

  const selectedStatus = selected ? statusForScanStatus(selected.scanStatus) : null;

  return (
    <div className="app">
      <div className="srOnly" role="status" aria-live="polite">
        {announcement}
      </div>

      <header className="topbar">
        <div className="brand">
          <RelictMark size={19} />
          <h1>Relict</h1>
        </div>
        <div className="searchWrap">
          <input
            ref={searchRef}
            className="search"
            placeholder="Search tools, skills, projects, capabilities… (press /)"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <button
          className={`iconToggle ${portfolioMode ? "active" : ""}`}
          onClick={() => setPortfolioMode((v) => !v)}
          title="Switch to the curated public portfolio view"
        >
          Portfolio
        </button>
        <button className={`iconToggle ${statsOpen ? "active" : ""}`} onClick={() => (statsOpen ? setStatsOpen(false) : openStats())}>
          Stats
        </button>
        <button className={`iconToggle ${filtersOpen ? "active" : ""}`} onClick={() => (filtersOpen ? setFiltersOpen(false) : openFilters())}>
          Filters{activeFilterCount > 0 ? ` (${activeFilterCount})` : ""}
        </button>
        <button className="themeToggle" onClick={cycleTheme} title={`Theme: ${choice}`}>
          {THEME_ICON[choice]}
        </button>
        <a className="credit" href="https://github.com/harry-sandhu" target="_blank" rel="noreferrer">
          Built by harry-sandhu
        </a>
        <a className="credit" href="https://www.youtube.com/@DevinDespair" target="_blank" rel="noreferrer">
          by DevinDespair
        </a>
      </header>

      {portfolioMode ? (
        <PortfolioView data={portfolio} fetchFailed={portfolioFetchFailed} />
      ) : (
      <div className="graphShell">
        <GraphView
          ref={graphRef}
          data={data}
          visibleTypes={visibleTypes}
          highlightIds={highlightIds}
          selectedId={selected?.id ?? null}
          mode={mode}
          minDegree={minDegree}
          orphansOnly={orphansOnly}
          focusHops={viewStack.length ? hopDepth : 1}
          onSelect={selectNode}
        />

        {viewStack.length > 0 && (
          <div className="breadcrumbBar">
            <button className="crumb" onClick={goHome}>
              Full map
            </button>
            {viewStack.map((id, i) => {
              const n = data.nodes.find((x) => x.id === id);
              return (
                <span key={id}>
                  <span className="crumbSep">/</span>
                  <button
                    className={`crumb ${i === viewStack.length - 1 ? "current" : ""}`}
                    onClick={() => goToCrumb(i)}
                    disabled={i === viewStack.length - 1}
                  >
                    {n ? disambiguatedLabel(n) : id}
                  </button>
                </span>
              );
            })}
            <span className="breadcrumbMeta">
              {focusClusterIds?.length ?? 0} nodes within {hopDepth} hop{hopDepth > 1 ? "s" : ""}
            </span>
            <span className="hopToggle">
              <button className={hopDepth === 1 ? "active" : ""} onClick={() => setHopDepth(1)}>
                1-hop
              </button>
              <button className={hopDepth === 2 ? "active" : ""} onClick={() => setHopDepth(2)}>
                2-hop
              </button>
            </span>
            <button className="crumbBack" onClick={goBack}>
              ← Back
            </button>
          </div>
        )}

        {statsOpen && (
          <>
            <div className="drawerBackdrop" onClick={() => setStatsOpen(false)} />
            <div className="drawer statsDrawerPanel">
              <button className="drawerClose" onClick={() => setStatsOpen(false)} aria-label="Close stats">
                ×
              </button>
              <Overview stats={data.stats} mode={mode} graphNodeCount={data.nodes.length} />
            </div>
          </>
        )}

        {filtersOpen && (
          <>
            <div className="drawerBackdrop" onClick={() => setFiltersOpen(false)} />
            <div className="drawer filtersDrawerPanel">
              <button className="drawerClose" onClick={() => setFiltersOpen(false)} aria-label="Close filters">
                ×
              </button>
              <div className="filterTabs">
                {(["browse", "types", "connectivity", "legend"] as const).map((tab) => (
                  <button key={tab} className={filterTab === tab ? "active" : ""} onClick={() => setFilterTab(tab)}>
                    {tab === "browse" ? "Browse" : tab === "types" ? "Types" : tab === "connectivity" ? "Links" : "Legend"}
                  </button>
                ))}
              </div>

              {filterTab === "browse" && (
                <div className="filterTabPanel">
                  <h3>Jump to</h3>
                  <JumpCombobox groups={jumpGroups} mode={mode} labelFor={disambiguatedLabel} onPick={jumpTo} />

                  {highlightIds ? (
                    <>
                      <h3>Matches ({highlightIds.size})</h3>
                      <ul className="matchList">
                        {matchList.map((n) => (
                          <li key={n.id}>
                            <button
                              className={n.id === selected?.id ? "active" : ""}
                              onClick={() => {
                                setViewStack([]);
                                selectNode(n);
                                graphRef.current?.resetView();
                              }}
                            >
                              <span className="dot" style={{ background: TYPE_COLORS[n.type][mode] }} />
                              {disambiguatedLabel(n)}
                            </button>
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : (
                    <p className="scopeNote">Type above to find and jump straight to any node on the map.</p>
                  )}
                </div>
              )}

              {filterTab === "types" && (
                <div className="filterTabPanel">
                  <h3>Filter by type</h3>
                  <p className="scopeNote">
                    {(data.stats.total_records - data.nodes.length).toLocaleString()} individual source files are
                    indexed and searchable, just not drawn on the map. The swatch button solos that type.
                  </p>
                  {ALL_TYPES.map((t) => (
                    <div key={t} className="filterRow">
                      <label>
                        <input type="checkbox" checked={visibleTypes.has(t)} onChange={() => toggleType(t)} />
                        {t} <span className="count">{nodeCounts[t] ?? 0}</span>
                      </label>
                      <button
                        className="dotBtn"
                        aria-label={`Solo ${t}`}
                        title={`Solo ${t}`}
                        onClick={() => soloType(t)}
                      >
                        <span className="dot" style={{ background: TYPE_COLORS[t][mode] }} />
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {filterTab === "connectivity" && (
                <div className="filterTabPanel">
                  <h3>Connectivity</h3>
                  <p className="scopeNote">Hide low-connection noise, or isolate the islands with no links at all.</p>
                  <div className="degreeSteps">
                    {DEGREE_STEPS.map((d) => (
                      <button
                        key={d}
                        className={minDegree === d && !orphansOnly ? "active" : ""}
                        onClick={() => {
                          setMinDegree(d);
                          setOrphansOnly(false);
                        }}
                      >
                        {d === 0 ? "All" : `${d}+`} <span className="stepCount">{degreeCounts.get(d) ?? 0}</span>
                      </button>
                    ))}
                    <button className={orphansOnly ? "active" : ""} onClick={() => setOrphansOnly((v) => !v)}>
                      Orphans only <span className="stepCount">{degreeCounts.get(-1) ?? 0}</span>
                    </button>
                  </div>

                  <h3>Local-view radius</h3>
                  <p className="scopeNote">How many hops stay in focus when you drill into a node (also in the breadcrumb bar).</p>
                  <span className="hopToggle standalone">
                    <button className={hopDepth === 1 ? "active" : ""} onClick={() => setHopDepth(1)}>
                      1-hop
                    </button>
                    <button className={hopDepth === 2 ? "active" : ""} onClick={() => setHopDepth(2)}>
                      2-hop
                    </button>
                  </span>
                </div>
              )}

              {filterTab === "legend" && (
                <div className="filterTabPanel">
                  <h3>Node colors</h3>
                  <ul className="edgeLegend">
                    {ALL_TYPES.filter((t) => nodeCounts[t]).map((t) => (
                      <li key={t}>
                        <span className="dot" style={{ background: TYPE_COLORS[t][mode] }} /> {t}
                      </li>
                    ))}
                  </ul>

                  <h3>Edge styles</h3>
                  <ul className="edgeLegend">
                    <li>
                      <span className="edgeSwatch solid thick" /> contains <span className="edgeConf">verified</span>
                    </li>
                    <li>
                      <span className="edgeSwatch dashed" /> depends on <span className="edgeConf">inferred</span>
                    </li>
                    <li>
                      <span className="edgeSwatch solid thin" /> shares component <span className="edgeConf">inferred</span>
                    </li>
                  </ul>

                  <h3>Shortcuts</h3>
                  <dl className="shortcutList">
                    <div>
                      <dt>
                        <kbd>/</kbd>
                      </dt>
                      <dd>Search</dd>
                    </div>
                    <div>
                      <dt>
                        <kbd>esc</kbd>
                      </dt>
                      <dd>Go back, then clear</dd>
                    </div>
                    <div>
                      <dt>drag</dt>
                      <dd>Pan the map</dd>
                    </div>
                    <div>
                      <dt>scroll</dt>
                      <dd>Zoom</dd>
                    </div>
                    <div>
                      <dt>double-click</dt>
                      <dd>Peek at neighbors</dd>
                    </div>
                  </dl>
                </div>
              )}
            </div>
          </>
        )}

        {selected && (
          <div className="drawer detailPanel">
            <button className="drawerClose" onClick={() => setSelected(null)} aria-label="Close details">
              ×
            </button>
            <div className="detailHead">
              <span className="dot large" style={{ background: TYPE_COLORS[selected.type][mode] }} />
              <div>
                <h2>{disambiguatedLabel(selected)}</h2>
                <p className="typeLabel">{selected.type}</p>
              </div>
            </div>
            {selectedStatus && (
              <p className={`statusBadge ${selectedStatus}`} style={{ color: STATUS_COLORS[selectedStatus][mode] }}>
                ● {selected.scanStatus.replace(/_/g, " ")}
              </p>
            )}
            {selected.path && (
              <p className="pathRow">
                <strong>Path</strong>
                <code>{selected.path}</code>
              </p>
            )}
            {selected.projectRoot && selected.projectRoot !== selected.path && (
              <p className="pathRow">
                <strong>Project</strong>
                <code>{selected.projectRoot}</code>
              </p>
            )}
            <div className="metaGrid">
              {selected.language && (
                <div>
                  <strong>Language</strong>
                  {selected.language}
                </div>
              )}
              {selected.sizeBytes != null && (
                <div>
                  <strong>Size</strong>
                  {fmtSize(selected.sizeBytes)}
                </div>
              )}
              <div>
                <strong>Confidence</strong>
                {selected.confidence}
              </div>
            </div>
            {selected.description && <p className="desc">{selected.description}</p>}

            {selected.type !== "external_dependency" || relatedEdges.length > 0 ? (
              <button className="focusBtn" onClick={() => enterLocalView(selected.id)}>
                Focus on this node →
              </button>
            ) : null}

            {relatedEdges.length > 0 && (
              <>
                <h3>Relationships ({relatedEdges.length})</h3>
                <ul className="relList">
                  {relatedEdges.map((e, i) => {
                    const outgoing = e.source === selected.id;
                    const otherId = outgoing ? e.target : e.source;
                    const other = data.nodes.find((n) => n.id === otherId);
                    return (
                      <li key={i} className={e.confidence}>
                        <span className="relArrow">{outgoing ? "→" : "←"}</span>
                        {e.type.replace(/_/g, " ")}{" "}
                        <button className="relTarget" onClick={() => other && enterLocalView(other.id)}>
                          {other ? disambiguatedLabel(other) : otherId}
                        </button>
                        <span className="conf"> ({e.confidence})</span>
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
            <p className="hint">Inspect the real source before reusing it.</p>
          </div>
        )}

        <div className="graphControls">
          <button className="ctrlBtn" onClick={() => graphRef.current?.resetView()} title="Fit all nodes in view">
            ⤢ Reset view
          </button>
          <button className="ctrlBtn" onClick={() => graphRef.current?.exportPNG()} title="Save current view as PNG">
            ⬇ Export PNG
          </button>
        </div>
      </div>
      )}
    </div>
  );
}
