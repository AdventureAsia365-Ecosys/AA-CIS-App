// app/_kit/density.ts
// CIS admin's density store (AA-1295): the kit core store (core/density.ts) bound to the CIS key `cis_density`.
// app/layout.tsx puts `densityStore.restoreScript()` in its <head>; the switch is in the top bar.
// No "use client": the server root layout reads the restore script from here.

import { createDensityStore } from "./core/density";

export const densityStore = createDensityStore({ storageKey: "cis_density" });
