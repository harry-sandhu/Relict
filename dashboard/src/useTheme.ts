import { useEffect, useState } from "react";

type ThemeChoice = "light" | "dark" | "system";

function systemPrefersDark(): boolean {
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? true;
}

function readStored(): ThemeChoice {
  try {
    const v = localStorage.getItem("global-theme");
    if (v === "light" || v === "dark") return v;
  } catch {
    /* ignore */
  }
  return "system";
}

export function useTheme(): { mode: "light" | "dark"; choice: ThemeChoice; cycleTheme: () => void } {
  const [choice, setChoice] = useState<ThemeChoice>(readStored);
  const [systemDark, setSystemDark] = useState(systemPrefersDark);

  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => setSystemDark(mq.matches);
    mq.addEventListener?.("change", onChange);
    return () => mq.removeEventListener?.("change", onChange);
  }, []);

  const mode: "light" | "dark" = choice === "system" ? (systemDark ? "dark" : "light") : choice;

  useEffect(() => {
    const root = document.documentElement;
    if (choice === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", choice);
    try {
      if (choice === "system") localStorage.removeItem("global-theme");
      else localStorage.setItem("global-theme", choice);
    } catch {
      /* ignore */
    }
  }, [choice]);

  function cycleTheme() {
    setChoice((prev) => (prev === "system" ? "light" : prev === "light" ? "dark" : "system"));
  }

  return { mode, choice, cycleTheme };
}
