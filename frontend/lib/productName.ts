// frontend/lib/productName.ts
// S300 UI audit K-7 (P2-06): the one name of this app, wherever a person reads it: the browser tab (root metadata and the
// admin shell's appName), the sign-in title, the sidebar brand line and its accessible name. It was "CIS Internal" on
// sign-in, "CIS ADMIN" in the sidebar and "CIS admin" in the tab. Dependency-free, so a server file can import it.

/** The product name ("CIS admin"). */
export const PRODUCT_NAME = "CIS admin";
