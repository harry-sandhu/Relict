import { useEffect, useMemo, useRef, useState } from "react";
import { GraphNode, TYPE_COLORS } from "./types";

interface Group {
  type: string;
  nodes: GraphNode[];
}

interface Props {
  groups: Group[];
  mode: "light" | "dark";
  labelFor: (n: GraphNode) => string;
  onPick: (id: string) => void;
}

// A real ARIA combobox: type to filter, ArrowUp/Down to move, Enter to pick,
// Escape to close. Built to replace a flat <select> with ~2,000 options
// (unusable on touch, no type-ahead past the browser's single-letter jump)
// and to double as the keyboard/screen-reader path to any node on the map,
// since the canvas itself can't be a real focus target.
export default function JumpCombobox({ groups, mode, labelFor, onPick }: Props) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const listRef = useRef<HTMLUListElement | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);

  const flat = useMemo(() => {
    const q = query.trim().toLowerCase();
    const out: { node: GraphNode; type: string; groupStart: boolean }[] = [];
    for (const g of groups) {
      const matches = q ? g.nodes.filter((n) => labelFor(n).toLowerCase().includes(q)) : g.nodes;
      matches.slice(0, 200).forEach((n, i) => out.push({ node: n, type: g.type, groupStart: i === 0 }));
    }
    return out;
  }, [groups, query, labelFor]);

  useEffect(() => setActiveIndex(0), [query, open]);

  useEffect(() => {
    function onDocClick(e: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  useEffect(() => {
    const el = listRef.current?.querySelector(`[data-idx="${activeIndex}"]`);
    el?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  function pick(id: string) {
    onPick(id);
    setQuery("");
    setOpen(false);
    inputRef.current?.blur();
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (!open && (e.key === "ArrowDown" || e.key === "Enter")) {
      setOpen(true);
      return;
    }
    if (!open) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((i) => Math.min(i + 1, flat.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const item = flat[activeIndex];
      if (item) pick(item.node.id);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  }

  const activeId = flat[activeIndex] ? `jump-opt-${flat[activeIndex].node.id}` : undefined;

  return (
    <div className="combobox" ref={rootRef}>
      <input
        ref={inputRef}
        type="text"
        role="combobox"
        aria-expanded={open}
        aria-controls="jump-listbox"
        aria-activedescendant={open ? activeId : undefined}
        aria-autocomplete="list"
        className="jumpInput"
        placeholder="Type to find a project, tool, skill, agent…"
        value={query}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
        }}
        onKeyDown={onKeyDown}
      />
      {open && (
        <ul className="combobox-list" role="listbox" id="jump-listbox" ref={listRef}>
          {flat.length === 0 && <li className="combobox-empty">No matches</li>}
          {flat.map((item, i) => (
            <li key={item.node.id}>
              {item.groupStart && <div className="combobox-group">{item.type}</div>}
              <button
                type="button"
                id={`jump-opt-${item.node.id}`}
                data-idx={i}
                role="option"
                aria-selected={i === activeIndex}
                className={`combobox-option ${i === activeIndex ? "active" : ""}`}
                onMouseEnter={() => setActiveIndex(i)}
                onClick={() => pick(item.node.id)}
              >
                <span className="dot" style={{ background: TYPE_COLORS[item.node.type]?.[mode] ?? "#898781" }} />
                {labelFor(item.node)}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
