import { forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState } from "react";
import {
  forceCenter,
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  Simulation,
  SimulationNodeDatum,
} from "d3-force";
import { select } from "d3-selection";
import { zoom, ZoomTransform, zoomIdentity } from "d3-zoom";
import { drag } from "d3-drag";
import { GraphData, GraphEdge, GraphNode, TYPE_COLORS } from "./types";

interface SimNode extends SimulationNodeDatum, GraphNode {
  degree: number;
}
interface SimLink {
  source: SimNode;
  target: SimNode;
  type: string;
  confidence: string;
}

interface Props {
  data: GraphData;
  visibleTypes: Set<string>;
  highlightIds: Set<string> | null;
  selectedId: string | null;
  mode: "light" | "dark";
  minDegree: number;
  orphansOnly: boolean;
  /** How many hops out from `selectedId` stay undimmed/labeled when it's acting as a navigation focus (vs. just a click-selection). */
  focusHops: number;
  onSelect: (node: GraphNode | null) => void;
}

export interface GraphViewHandle {
  resetView: () => void;
  exportPNG: () => void;
  /** Animates the camera to frame exactly these nodes (by id) within the SAME persistent graph -- nothing is removed or rebuilt, so the rest of the graph stays visible (dimmed) underneath, and d3's zoom transition naturally pulls back and glides across when the target is far from the current view. */
  focusOnNodes: (nodeIds: string[], duration?: number) => Promise<void>;
}

const SURFACE = { light: "#fcfcfb", dark: "#1a1a19" };
const BASE_RADIUS: Record<string, number> = { project: 8, tool: 5.5, skill: 6, agent: 6, documentation: 4 };

function hopNeighborSet(id: string, hops: number, idx: Map<string, Set<string>>): Set<string> {
  let frontier = new Set([id]);
  const visited = new Set([id]);
  for (let h = 0; h < hops; h++) {
    const next = new Set<string>();
    for (const cur of frontier) {
      for (const nb of idx.get(cur) ?? []) {
        if (!visited.has(nb)) {
          next.add(nb);
          visited.add(nb);
        }
      }
    }
    frontier = next;
  }
  visited.delete(id);
  return visited;
}

function GraphView(
  { data, visibleTypes, highlightIds, selectedId, mode, minDegree, orphansOnly, focusHops, onSelect }: Props,
  ref: React.Ref<GraphViewHandle>
) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const tooltipRef = useRef<HTMLDivElement | null>(null);
  const simRef = useRef<Simulation<SimNode, SimLink> | null>(null);
  const transformRef = useRef<ZoomTransform>(zoomIdentity);
  const hoveredRef = useRef<SimNode | null>(null);
  const zoomBehaviorRef = useRef<ReturnType<typeof zoom<HTMLCanvasElement, unknown>> | null>(null);
  const drawRef = useRef<() => void>(() => {});
  const resetViewRef = useRef<() => void>(() => {});
  const focusOnNodesRef = useRef<(ids: string[], duration: number) => Promise<void>>(async () => {});
  const [hoverNode, setHoverNode] = useState<GraphNode | null>(null);

  useImperativeHandle(
    ref,
    () => ({
      resetView: () => resetViewRef.current(),
      exportPNG: () => {
        const canvas = canvasRef.current;
        if (!canvas) return;
        const link = document.createElement("a");
        link.download = `global-map-${new Date().toISOString().slice(0, 10)}.png`;
        link.href = canvas.toDataURL("image/png");
        link.click();
      },
      focusOnNodes: (ids, duration = 600) => focusOnNodesRef.current(ids, duration),
    }),
    []
  );

  // The simulation/draw-loop effect below only re-runs when `data` changes
  // (rebuilding physics is expensive and shouldn't happen for a filter
  // toggle, a search keystroke, a selection, or a theme flip). Everything
  // the draw function needs beyond that is read from these refs instead of
  // closed-over props, so a redraw always sees the CURRENT value rather
  // than whatever was true when the effect last ran.
  const visibleTypesRef = useRef(visibleTypes);
  const highlightIdsRef = useRef(highlightIds);
  const selectedIdRef = useRef(selectedId);
  const modeRef = useRef(mode);
  const minDegreeRef = useRef(minDegree);
  const orphansOnlyRef = useRef(orphansOnly);
  const focusNeighborSetRef = useRef<Set<string> | null>(null);

  const neighborIndex = useMemo(() => {
    const idx = new Map<string, Set<string>>();
    for (const e of data.edges) {
      if (!idx.has(e.source)) idx.set(e.source, new Set());
      if (!idx.has(e.target)) idx.set(e.target, new Set());
      idx.get(e.source)!.add(e.target);
      idx.get(e.target)!.add(e.source);
    }
    return idx;
  }, [data]);

  useEffect(() => {
    visibleTypesRef.current = visibleTypes;
    highlightIdsRef.current = highlightIds;
    selectedIdRef.current = selectedId;
    modeRef.current = mode;
    minDegreeRef.current = minDegree;
    orphansOnlyRef.current = orphansOnly;
    focusNeighborSetRef.current = selectedId ? hopNeighborSet(selectedId, focusHops, neighborIndex) : null;
    drawRef.current();
  }, [visibleTypes, highlightIds, selectedId, mode, minDegree, orphansOnly, focusHops, neighborIndex]);

  function isNodeVisible(n: SimNode): boolean {
    if (!visibleTypesRef.current.has(n.type)) return false;
    if (orphansOnlyRef.current) return n.degree === 0;
    return n.degree >= minDegreeRef.current;
  }

  useEffect(() => {
    const canvasEl = canvasRef.current;
    if (!canvasEl) return;
    const ctxEl = canvasEl.getContext("2d");
    if (!ctxEl) return;
    const canvas: HTMLCanvasElement = canvasEl;
    const ctx: CanvasRenderingContext2D = ctxEl;

    const byId = new Map<string, GraphNode>(data.nodes.map((n) => [n.id, n]));
    const degree = new Map<string, number>();
    for (const e of data.edges as GraphEdge[]) {
      degree.set(e.source, (degree.get(e.source) ?? 0) + 1);
      degree.set(e.target, (degree.get(e.target) ?? 0) + 1);
    }
    const nodes: SimNode[] = data.nodes.map((n) => ({ ...n, degree: degree.get(n.id) ?? 0 }));
    const nodeById = new Map<string, SimNode>(nodes.map((n) => [n.id, n]));
    const links: SimLink[] = [];
    for (const e of data.edges as GraphEdge[]) {
      const s = nodeById.get(e.source);
      const t = nodeById.get(e.target);
      if (s && t) links.push({ source: s, target: t, type: e.type, confidence: e.confidence });
    }

    const sim = forceSimulation(nodes)
      .force(
        "link",
        forceLink<SimNode, SimLink>(links)
          .id((d) => d.id)
          .distance((l) => (l.type === "contains" ? 42 : 95))
          .strength((l) => (l.type === "contains" ? 0.7 : 0.15))
      )
      .force("charge", forceManyBody().strength(-90).distanceMax(600))
      .force("collide", forceCollide((d: SimNode) => nodeRadius(d) + 4))
      .force("center", forceCenter(0, 0))
      // Weak pull toward the origin so disconnected/weakly-linked nodes
      // (isolated projects, long dependency tails) don't drift unbounded
      // under charge repulsion -- without this a handful of outliers blow
      // out the bounding box and auto-fit zooms out to near nothing.
      .force("x", forceX(0).strength(0.025))
      .force("y", forceY(0).strength(0.025))
      .alphaDecay(0.025);
    simRef.current = sim;

    function nodeRadius(n: SimNode): number {
      const base = BASE_RADIUS[n.type] ?? 4;
      return base + Math.min(11, Math.sqrt(n.degree) * 1.7);
    }

    function resize() {
      const parent = canvas.parentElement;
      if (!parent) return;
      const dpr = window.devicePixelRatio || 1;
      canvas.width = parent.clientWidth * dpr;
      canvas.height = parent.clientHeight * dpr;
      canvas.style.width = parent.clientWidth + "px";
      canvas.style.height = parent.clientHeight + "px";
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    resize();
    window.addEventListener("resize", resize);

    const zoomBehavior = zoom<HTMLCanvasElement, unknown>()
      .scaleExtent([0.08, 7])
      .on("zoom", (ev) => {
        transformRef.current = ev.transform;
        draw();
      });
    zoomBehaviorRef.current = zoomBehavior;
    select(canvas).call(zoomBehavior as any);
    select(canvas).call(
      zoomBehavior.transform as any,
      zoomIdentity.translate(canvas.clientWidth / 2, canvas.clientHeight / 2)
    );

    function nodeAt(mx: number, my: number): SimNode | null {
      const t = transformRef.current;
      const [x, y] = t.invert([mx, my]);
      let best: SimNode | null = null;
      let bestDist = 16 / t.k;
      for (const n of nodes) {
        if (!isNodeVisible(n)) continue;
        const dx = (n.x ?? 0) - x;
        const dy = (n.y ?? 0) - y;
        const d = Math.hypot(dx, dy);
        const r = nodeRadius(n) + 3;
        if (d < Math.max(r, bestDist)) {
          best = n;
          bestDist = d;
        }
      }
      return best;
    }

    function percentileBounds(targetNodes: SimNode[]) {
      // Trim the extreme 3% on each axis so a handful of stray outliers
      // (a node or two that drifted far under repulsion) can't dominate
      // the fit -- the view fits the actual cluster, not the stragglers.
      const xs = targetNodes.map((n) => n.x ?? 0).sort((a, b) => a - b);
      const ys = targetNodes.map((n) => n.y ?? 0).sort((a, b) => a - b);
      const lo = Math.floor(xs.length * 0.03);
      const hi = Math.ceil(xs.length * 0.97) - 1;
      return {
        minX: xs[lo], maxX: xs[Math.max(lo, hi)],
        minY: ys[lo], maxY: ys[Math.max(lo, hi)],
      };
    }

    let autoFitted = false;
    function fitToNodes(targetNodes: SimNode[], duration: number, trim = false, onDone?: () => void) {
      if (targetNodes.length === 0) {
        onDone?.();
        return;
      }
      const w = canvas.clientWidth, h = canvas.clientHeight;
      // Fixed 60px padding ate a disproportionate share of a phone-width
      // viewport (120px of 390px = 31%), shrinking the fit far more than
      // necessary. Scale padding down on small screens instead.
      const pad = Math.max(24, Math.min(60, Math.min(w, h) * 0.12));
      const { minX, maxX, minY, maxY } = trim && targetNodes.length > 10
        ? percentileBounds(targetNodes)
        : (() => {
            let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
            for (const n of targetNodes) {
              minX = Math.min(minX, n.x ?? 0);
              maxX = Math.max(maxX, n.x ?? 0);
              minY = Math.min(minY, n.y ?? 0);
              maxY = Math.max(maxY, n.y ?? 0);
            }
            return { minX, maxX, minY, maxY };
          })();
      const dataW = Math.max(1, maxX - minX), dataH = Math.max(1, maxY - minY);
      const scale = Math.min(3.5, Math.min((w - pad * 2) / dataW, (h - pad * 2) / dataH));
      const cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
      const t = zoomIdentity.translate(w / 2, h / 2).scale(scale).translate(-cx, -cy);
      const sel = select(canvas) as any;
      if (duration > 0) {
        const tr = sel.transition().duration(duration).call(zoomBehavior.transform, t);
        if (onDone) tr.on("end", onDone).on("interrupt", onDone);
      } else {
        sel.call(zoomBehavior.transform, t);
        onDone?.();
      }
    }

    const dragBehavior = drag<HTMLCanvasElement, unknown>()
      .subject((ev) => {
        const rect = canvas.getBoundingClientRect();
        return nodeAt(ev.x - rect.left, ev.y - rect.top);
      })
      .on("start", (ev) => {
        if (!ev.subject) return;
        ev.subject.fx = ev.subject.x;
        ev.subject.fy = ev.subject.y;
      })
      .on("drag", (ev) => {
        if (!ev.subject) return;
        const t = transformRef.current;
        const rect = canvas.getBoundingClientRect();
        const [x, y] = t.invert([ev.x - rect.left, ev.y - rect.top]);
        ev.subject.fx = x;
        ev.subject.fy = y;
        sim.alpha(0.3).restart();
      })
      .on("end", (ev) => {
        if (!ev.subject) return;
        ev.subject.fx = null;
        ev.subject.fy = null;
      });
    select(canvas).call(dragBehavior as any);

    canvas.addEventListener("click", (ev) => {
      const rect = canvas.getBoundingClientRect();
      const n = nodeAt(ev.clientX - rect.left, ev.clientY - rect.top);
      onSelect(n ? byId.get(n.id) ?? null : null);
    });

    canvas.addEventListener("dblclick", (ev) => {
      ev.preventDefault();
      const rect = canvas.getBoundingClientRect();
      const n = nodeAt(ev.clientX - rect.left, ev.clientY - rect.top);
      if (!n) return;
      const neighborIds = neighborIndex.get(n.id);
      const cluster = [n, ...nodes.filter((o) => neighborIds?.has(o.id))];
      fitToNodes(cluster, 450);
    });

    canvas.addEventListener("mousemove", (ev) => {
      const rect = canvas.getBoundingClientRect();
      const n = nodeAt(ev.clientX - rect.left, ev.clientY - rect.top);
      canvas.style.cursor = n ? "pointer" : "grab";
      if (n !== hoveredRef.current) {
        hoveredRef.current = n;
        setHoverNode(n ? byId.get(n.id) ?? null : null);
        draw();
      }
      const tip = tooltipRef.current;
      if (tip && n) {
        tip.style.left = `${ev.clientX + 14}px`;
        tip.style.top = `${ev.clientY + 14}px`;
      }
    });
    canvas.addEventListener("mouseleave", () => {
      if (hoveredRef.current) {
        hoveredRef.current = null;
        setHoverNode(null);
        draw();
      }
    });

    function draw() {
      const t = transformRef.current;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      const mode = modeRef.current;
      const highlightIds = highlightIdsRef.current;
      const selectedId = selectedIdRef.current;
      const hovered = hoveredRef.current;
      const focusId = hovered?.id ?? selectedId;
      // A transient hover always peeks 1-hop, regardless of the deliberate
      // focus hop-depth setting; an actual selection/drill-down focus uses
      // the configured radius (hopNeighborSet, recomputed in the ref-sync
      // effect whenever selectedId/focusHops changes).
      const focusNeighbors = hovered ? neighborIndex.get(hovered.id) ?? null : focusNeighborSetRef.current;

      ctx.save();
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = SURFACE[mode];
      ctx.fillRect(0, 0, w, h);
      ctx.translate(t.x, t.y);
      ctx.scale(t.k, t.k);

      // Viewport culling: once zoomed into a local view, most of a
      // few-thousand-node graph sits off-screen. Skipping draw calls for
      // anything outside the visible world-space rect (plus a margin so
      // edges/labels straddling the edge don't pop) keeps frame cost tied
      // to what's on screen, not total graph size.
      const margin = 80 / t.k;
      const viewMinX = -t.x / t.k - margin;
      const viewMinY = -t.y / t.k - margin;
      const viewMaxX = (w - t.x) / t.k + margin;
      const viewMaxY = (h - t.y) / t.k + margin;
      const inView = (x: number, y: number) => x >= viewMinX && x <= viewMaxX && y >= viewMinY && y <= viewMaxY;

      ctx.lineWidth = 1 / t.k;
      for (const l of links) {
        if (!isNodeVisible(l.source) || !isNodeVisible(l.target)) continue;
        if (!inView(l.source.x ?? 0, l.source.y ?? 0) && !inView(l.target.x ?? 0, l.target.y ?? 0)) continue;
        const isFocusEdge = !!focusId && (l.source.id === focusId || l.target.id === focusId);
        const queryDim = highlightIds && !(highlightIds.has(l.source.id) && highlightIds.has(l.target.id));
        const focusDim = focusId && !isFocusEdge;
        let alpha = l.confidence === "verified" ? 0.4 : 0.16;
        if (queryDim) alpha *= 0.15;
        if (focusDim) alpha *= 0.12;
        if (isFocusEdge) alpha = 0.9;
        ctx.strokeStyle = isFocusEdge
          ? (mode === "dark" ? "rgba(240,239,236,0.85)" : "rgba(11,11,11,0.65)")
          : `rgba(140,160,190,${alpha})`;
        ctx.lineWidth = (isFocusEdge ? 1.6 : 1) / t.k;
        ctx.setLineDash(l.type === "depends_on" ? [3 / t.k, 3 / t.k] : []);
        ctx.beginPath();
        ctx.moveTo(l.source.x ?? 0, l.source.y ?? 0);
        ctx.lineTo(l.target.x ?? 0, l.target.y ?? 0);
        ctx.stroke();
      }
      ctx.setLineDash([]);

      for (const n of nodes) {
        if (!isNodeVisible(n)) continue;
        if (!inView(n.x ?? 0, n.y ?? 0)) continue;
        const queryDim = highlightIds && !highlightIds.has(n.id);
        const focusDim = focusId && n.id !== focusId && !focusNeighbors?.has(n.id);
        const dimmed = queryDim || focusDim;
        const r = nodeRadius(n);
        ctx.globalAlpha = dimmed ? 0.12 : 1;
        ctx.beginPath();
        ctx.arc(n.x ?? 0, n.y ?? 0, r, 0, Math.PI * 2);
        ctx.fillStyle = TYPE_COLORS[n.type]?.[mode] ?? "#898781";
        ctx.fill();
        if (n.id === selectedId || n.id === hovered?.id) {
          ctx.lineWidth = 2.5 / t.k;
          ctx.strokeStyle = mode === "dark" ? "#f0efec" : "#0b0b0b";
          ctx.stroke();
        }
        if (n.scanStatus === "missing") {
          ctx.lineWidth = 2 / t.k;
          ctx.strokeStyle = "#d03b3b";
          ctx.stroke();
        }
        if ((t.k > 1.1 || n.id === focusId || focusNeighbors?.has(n.id)) && !dimmed) {
          ctx.fillStyle = mode === "dark" ? "#f0efec" : "#0b0b0b";
          ctx.font = `${Math.max(10, 11 / t.k)}px system-ui, sans-serif`;
          ctx.fillText(n.label, (n.x ?? 0) + r + 3, (n.y ?? 0) + 3);
        }
      }
      ctx.globalAlpha = 1;
      ctx.restore();
    }
    drawRef.current = draw;
    resetViewRef.current = () => fitToNodes(nodes, 400, true);

    focusOnNodesRef.current = (ids, duration) =>
      new Promise((resolve) => {
        const targets = ids.map((id) => nodeById.get(id)).filter((n): n is SimNode => !!n);
        fitToNodes(targets, duration, false, resolve);
      });

    let tickCount = 0;
    let finalFitted = false;
    sim.on("tick", () => {
      tickCount++;
      draw();
      // Fit quickly once nodes have had a handful of ticks to spread out --
      // waiting for the simulation to fully cool (alpha < 0.06, ~1.8s at
      // this decay rate) left a dead, unframed pause after every data swap,
      // which is especially bad for the small subgraphs a local-view drill
      // down produces. Larger graphs (the full map) get a second, gentler
      // re-fit once things actually settle, to correct for residual drift
      // the early fit couldn't have accounted for.
      if (!autoFitted && (sim.alpha() < 0.25 || tickCount > 24)) {
        autoFitted = true;
        fitToNodes(nodes, 350, true);
      } else if (autoFitted && !finalFitted && nodes.length > 40 && sim.alpha() < 0.06) {
        finalFitted = true;
        fitToNodes(nodes, 500, true);
      }
    });
    draw();

    return () => {
      sim.stop();
      window.removeEventListener("resize", resize);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  return (
    <div style={{ position: "relative", width: "100%", height: "100%" }}>
      <canvas
        ref={canvasRef}
        style={{ width: "100%", height: "100%", display: "block", cursor: "grab" }}
        role="img"
        aria-label={`Visual map of ${data.nodes.length} projects, tools, skills and agents and how they connect. This view is mouse/touch-only; use the Jump to search in the Filters panel to reach any node by keyboard.`}
      />
      <div ref={tooltipRef} className={`graphTooltip ${hoverNode ? "visible" : ""}`}>
        {hoverNode && (
          <>
            <strong>{hoverNode.label}</strong>
            <span className="tooltipType">{hoverNode.type}</span>
            {hoverNode.language && <span className="tooltipMeta">{hoverNode.language}</span>}
          </>
        )}
      </div>
    </div>
  );
}

export default forwardRef(GraphView);
