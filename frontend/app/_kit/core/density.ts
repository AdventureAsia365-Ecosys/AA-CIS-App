// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/density.ts
// AA-1295 — the density of the staff apps, "comfortable" or "compact": the store behind the switch, the restore script
// of the root layout, and the cell padding of a DataTable. Same model as theme.ts.
//
// Each app makes ONE store with its own localStorage key:
//   export const densityStore = createDensityStore({ storageKey: "cis_density" });
// and puts `densityStore.restoreScript()` in an inline <script> in the <head> of its root layout.
//
// Model:
//   - the storage key holds the PERSON's choice; absent = the app's default applies. A choice that equals the default
//     is stored too, so a later change of the default does not move a person who chose.
//   - the APP's default is the argument of restoreScript (an admin setting the layout reads on the server); without one
//     it is "comfortable". The script writes it to <html data-density-default>, where the store reads it back.
//   - the density that applies is on <html data-density>, which drives the --aa-density-* variables (tokens.css). An
//     element inside the page may carry its own data-density to pin a region.
//
// No "use client": the module has no React and its functions guard `window` / `document`, so a server layout can read
// the script. Components subscribe through useSyncExternalStore (core/useDensity.ts).

export const DENSITIES = ["comfortable", "compact"] as const;
export type Density = (typeof DENSITIES)[number];
/** What applies when neither the person nor the app chose: the look the kit had before the setting. */
export const BASE_DENSITY: Density = "comfortable";

export const isDensity = (v: unknown): v is Density => DENSITIES.includes(v as Density);

export interface DensityStore {
  /** The localStorage key that holds the person's choice. */
  readonly storageKey: string;
  /** The person's choice, or null when there is none. */
  readChoice(): Density | null;
  /** The app's default, as the restore script got it. */
  readDefault(): Density;
  /** useSyncExternalStore subscribe: this tab's changes and the other tabs'. */
  subscribe(cb: () => void): () => void;
  /** The density that applies: the choice, else the app's default. */
  getSnapshot(): Density;
  getServerSnapshot(): Density;
  /** Store the person's choice and apply it at once. */
  setChoice(density: Density): void;
  /** The inline script for the root layout's <head>: applies the density before first paint. */
  restoreScript(appDefault?: string | null): string;
}

const KEY_RE = /^[A-Za-z0-9_:.-]{1,64}$/;

export function createDensityStore({ storageKey: key }: { storageKey: string }): DensityStore {
  if (!KEY_RE.test(key)) throw new Error(`density storage key must match ${KEY_RE}: ${JSON.stringify(key)}`);
  const listeners = new Set<() => void>();
  // Fallback when localStorage throws (blocked site data): the choice holds until the page is left.
  let memory: Density | null = null;

  function readChoice(): Density | null {
    if (typeof window === "undefined") return null;
    try {
      const v = window.localStorage.getItem(key);
      return isDensity(v) ? v : null;
    } catch {
      return memory;
    }
  }

  function readDefault(): Density {
    if (typeof document === "undefined") return BASE_DENSITY;
    const v = document.documentElement.getAttribute("data-density-default");
    return isDensity(v) ? v : BASE_DENSITY;
  }

  const getSnapshot = () => readChoice() ?? readDefault();

  function apply(): void {
    document.documentElement.setAttribute("data-density", getSnapshot());
    for (const l of listeners) l();
  }

  function subscribe(cb: () => void): () => void {
    listeners.add(cb);
    // key null: the other tab cleared the whole storage.
    const onStorage = (e: StorageEvent) => {
      if (e.key === key || e.key === null) apply();
    };
    if (typeof window !== "undefined") window.addEventListener("storage", onStorage);
    return () => {
      listeners.delete(cb);
      if (typeof window !== "undefined") window.removeEventListener("storage", onStorage);
    };
  }

  function setChoice(density: Density): void {
    if (typeof window === "undefined") return;
    memory = density;
    try {
      window.localStorage.setItem(key, density);
    } catch {
      // memory holds it
    }
    apply();
  }

  function restoreScript(appDefault?: string | null): string {
    const fallback = JSON.stringify(isDensity(appDefault) ? appDefault : BASE_DENSITY);
    return `
          (function() {
            var root = document.documentElement, density = ${fallback};
            root.setAttribute('data-density-default', density);
            try {
              var c = localStorage.getItem(${JSON.stringify(key)});
              if (c === 'comfortable' || c === 'compact') density = c;
            } catch (e) {}
            root.setAttribute('data-density', density);
          })();
        `;
  }

  return {
    storageKey: key, readChoice, readDefault, subscribe, getSnapshot, getServerSnapshot: () => BASE_DENSITY, setChoice,
    restoreScript,
  };
}

/** The padding of a DataTable's cells, as CSS lengths. */
export interface CellPadding { x: string; y: string; headY: string }

/** What a table without the `compact` prop uses: the density of the page (or of the region around the table). */
const DENSITY_CELLS: CellPadding = {
  x: "var(--aa-density-cell-x)", y: "var(--aa-density-cell-y)", headY: "var(--aa-density-head-y)",
};
const FIXED_COMPACT: CellPadding = { x: "10px", y: "12px", headY: "10px" };
const FIXED_WIDE: CellPadding = { x: "16px", y: "13px", headY: "10px" };

/** An explicit `compact` (true or false) fixes the padding whatever the density; undefined follows the density. */
export function cellPadding(compact: boolean | undefined): CellPadding {
  if (compact === undefined) return DENSITY_CELLS;
  return compact ? FIXED_COMPACT : FIXED_WIDE;
}
