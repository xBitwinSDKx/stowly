import { useEffect, useState } from "react";
import { useLocation, useNavigationType } from "react-router";

/** So lange hält ein Sprung höchstens; bis dahin steht alles, was nachlädt. */
const HOLD_MS = 10_000;

/** Damit nimmt jemand die Seite selbst in die Hand. */
const INPUTS = ["wheel", "touchstart", "pointerdown", "keydown"] as const;

/** Die Kennung hinter dem „#“; leer ohne sie, oder wenn sie nicht lesbar ist. */
function anchorOf(hash: string): string {
  try {
    return decodeURIComponent(hash.slice(1));
  } catch {
    return "";
  }
}

/**
 * Springt zu dem Abschnitt, den die Adresse hinter dem „#“ nennt (/einstellungen#aktualisierung): einmal im
 * Rahmen der App, für alle Verweise.
 *
 * Der Router springt nur, wenn das Ziel beim Wechsel schon dasteht. Hier laden Ansichten und Abschnitte
 * nach: Das Ziel erscheint später, und was darüber noch wächst, schiebt es wieder weg (Safari hält die
 * Stelle erst ab 27 selbst). Der Sprung wartet deshalb auf sein Ziel und wiederholt sich, sobald sich die
 * Größe der Seite ändert, bis jemand scrollt, tippt oder eine Taste drückt, höchstens `HOLD_MS`.
 *
 * Bei „Zurück“ und „Vor“ gilt die gemerkte Stelle (`ScrollRestoration` in Shell.tsx).
 */
export function useAnchor(): void {
  const location = useLocation();
  const [start] = useState(location);
  // Auch der Start der App zählt für den Router als „POP“, mit dem Schlüssel "default". Kommt jemand später
  // zu dieser Adresse zurück, trägt sie denselben Schlüssel, ist aber ein neues Objekt.
  const returning = useNavigationType() === "POP" && (location !== start || location.key !== "default");

  useEffect(() => {
    const id = anchorOf(location.hash);
    if (id === "" || returning) {
      return;
    }
    function jump() {
      // Jedes Mal neu gesucht: Der Platzhalter eines Abschnitts weicht dem Abschnitt selbst.
      const target = document.getElementById(id);
      if (target) {
        search.disconnect();
        target.scrollIntoView?.({ block: "start" });
      }
    }
    function stop() {
      search.disconnect();
      hold?.disconnect();
      clearTimeout(timer);
      for (const type of INPUTS) {
        window.removeEventListener(type, stop, true);
      }
    }
    const search = new MutationObserver(jump);
    const hold = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(jump);
    const timer = setTimeout(stop, HOLD_MS);
    for (const type of INPUTS) {
      window.addEventListener(type, stop, { capture: true, passive: true });
    }
    search.observe(document.body, { childList: true, subtree: true });
    hold?.observe(document.body);
    jump();
    return stop;
  }, [location, returning]);
}
