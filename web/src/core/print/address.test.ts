/**
 * Die Erlaubnis des Browsers für das lokale Netzwerk (address.ts): unter welchem Namen die App sie abfragt und
 * beobachtet.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { readPermission, watchPermissions } from "./address";

const nav = navigator as { permissions?: unknown };

afterEach(() => {
  delete nav.permissions;
});

/** Ein Browser, der die Erlaubnis unter diesen Namen kennt; bei jedem anderen wirft er wie die echten. */
function browserKnows(states: Record<string, string>) {
  const queried: string[] = [];
  const listeners = new Map<string, Set<() => void>>(Object.keys(states).map((name) => [name, new Set()]));
  const query = async ({ name }: { name: string }) => {
    queried.push(name);
    const own = listeners.get(name);
    if (!own) {
      throw new TypeError(`'${name}' is not a valid value for enumeration PermissionName.`);
    }
    return {
      state: states[name],
      addEventListener: (_type: string, listener: () => void) => own.add(listener),
      removeEventListener: (_type: string, listener: () => void) => own.delete(listener),
    };
  };
  Object.defineProperty(navigator, "permissions", { configurable: true, value: { query } });
  return {
    queried,
    /** Unter diesen Namen hört die App gerade zu. */
    watched: () => [...listeners].filter(([, own]) => own.size > 0).map(([name]) => name),
    change: (name: string) => listeners.get(name)?.forEach((listener) => listener()),
  };
}

describe("Erlaubnis für das lokale Netzwerk", () => {
  it("fragt nach dem Adressraum und nie nach dem alten Namen, wenn der Browser den neuen kennt", async () => {
    const browser = browserKnows({ "local-network": "prompt", "loopback-network": "granted", "local-network-access": "denied" });
    expect(await readPermission("local")).toBe("prompt");
    expect(await readPermission("loopback")).toBe("granted");
    expect(browser.queried).toEqual(["local-network", "loopback-network"]);
  });

  it("nimmt den alten Namen, wo es nur den gibt, und weiß ohne beide nichts", async () => {
    const browser = browserKnows({ "local-network-access": "denied" });
    expect(await readPermission("local")).toBe("denied");
    expect(await readPermission("loopback")).toBe("denied");
    expect(browser.queried).toEqual(["local-network", "local-network-access", "loopback-network", "local-network-access"]);

    browserKnows({});
    expect(await readPermission("local")).toBe("unknown");
    delete nav.permissions;
    expect(await readPermission("local")).toBe("unknown");
  });

  it("beobachtet beide Adressräume, den alten Namen nicht", async () => {
    const browser = browserKnows({ "local-network": "prompt", "loopback-network": "prompt", "local-network-access": "prompt" });
    const onChange = vi.fn();
    const stop = watchPermissions(onChange);
    await vi.waitFor(() => expect(browser.watched()).toEqual(["local-network", "loopback-network"]));
    expect(browser.queried).not.toContain("local-network-access");
    browser.change("local-network");
    browser.change("loopback-network");
    expect(onChange).toHaveBeenCalledTimes(2);
    stop();
    expect(browser.watched()).toEqual([]);
  });

  it("beobachtet den alten Namen, wo es nur den gibt", async () => {
    const browser = browserKnows({ "local-network-access": "prompt" });
    const onChange = vi.fn();
    const stop = watchPermissions(onChange);
    await vi.waitFor(() => expect(browser.watched()).toEqual(["local-network-access"]));
    browser.change("local-network-access");
    expect(onChange).toHaveBeenCalledTimes(1);
    stop();
    expect(browser.watched()).toEqual([]);
  });
});
