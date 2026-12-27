import { useContext, useEffect, useState } from "react";
import { UNSAFE_DataRouterStateContext, useLocation, useNavigationType } from "react-router";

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
 * Größe der Seite ändert, bis jemand scrollt, tippt oder eine Taste drückt, höchstens `HOLD_MS`. Wer ohne eine
 * dieser Eingaben scrollt (Statusleiste des iPhones, Vorleseprogramm), ist daran zu erkennen, dass sich nur die
 * Stelle ändert: Verschiebt der Browser sie selbst, hat die Seite auch eine neue Höhe.
 *
 * Beim Start und beim Neuladen springt er auch: Die gemerkte Stelle träfe nicht, weil noch nachlädt, was darüber
 * steht. Bei „Zurück“ und „Vor“ gilt die gemerkte Stelle, mit und ohne „#“. `ScrollRestoration` (Shell.tsx) stellt
 * sie nur einmal her, da ist die Seite oft noch zu kurz; hier wird sie genauso gehalten wie ein Abschnitt. Führt
 * „Zurück“ aus dem Assistenten oder der Scan-Ansicht hierher, beginnt der Rahmen erst jetzt: Das zählt wie ein Start.
 */
export function useAnchor(): void {
  const location = useLocation();
  const [start] = useState(location);
  // Start und Neuladen zählen für den Router als „POP“. Kommt jemand später zu dieser Adresse zurück, ist es ein
  // neues Objekt.
  const pop = useNavigationType() === "POP";
  const returning = pop && location !== start;
  // Führt ein Verweis aus dem Assistenten oder der Scan-Ansicht hierher, beginnt der Rahmen erst jetzt, die Seite nicht.
  const starting = pop && location === start;
  const place = useContext(UNSAFE_DataRouterStateContext)?.restoreScrollPosition;
  const remembered = returning && typeof place === "number" ? place : null;

  useEffect(() => {
    const id = anchorOf(location.hash);
    if (remembered === null && (id === "" || returning)) {
      return;
    }
    const page = document.documentElement;
    let own = window.scrollY;
    let height = page.scrollHeight;
    function moved() {
      if (page.scrollHeight === height && Math.abs(window.scrollY - own) > 1) {
        stop();
      }
    }
    function jump() {
      // Jedes Mal neu gesucht: Der Platzhalter eines Abschnitts weicht dem Abschnitt selbst.
      const target = remembered === null ? document.getElementById(id) : null;
      if (remembered !== null) {
        search.disconnect();
        window.scrollTo(0, remembered);
      } else if (target) {
        search.disconnect();
        target.scrollIntoView?.({ block: "start" });
      }
      own = window.scrollY;
      height = page.scrollHeight;
    }
    function stop() {
      search.disconnect();
      hold?.disconnect();
      clearTimeout(timer);
      window.removeEventListener("scroll", moved);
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
    // Beim Start springt auch der Browser selbst, ohne dass jemand scrollt.
    if (!starting) {
      window.addEventListener("scroll", moved, { passive: true });
    }
    search.observe(document.body, { childList: true, subtree: true });
    hold?.observe(document.body);
    jump();
    return stop;
  }, [location, returning, starting, remembered]);
}
