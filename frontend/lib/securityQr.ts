// frontend/lib/securityQr.ts
// AA-1366 — the authenticator enrolment's otpauth:// URI and its QR code, made on our server (no QR web service: the
// secret never leaves the BFF and the browser). The URI follows the Key URI format every authenticator app reads
// (Google Authenticator, Microsoft Authenticator, 1Password): label "issuer:account", secret, issuer, SHA1, 6 digits,
// 30 s. It matches the AA-CIS-Infra staff-totp-enroll tool (otpauth_uri), so both paths add the same kind of entry.
// The QR matrix comes from `uqr` (MIT, no dependencies) and is sent as one SVG path the page draws itself (no HTML
// injection).
import { encode } from "uqr";

export const TOTP_DIGITS = 6;   // technical-constant: what Cognito's TOTP uses (RFC 6238 defaults), not a policy
export const TOTP_PERIOD_S = 30; // technical-constant: idem

/** "AA Staff (dev)": the name the authenticator app shows above the codes. */
export function totpIssuer(env: string): string {
  return `AA Staff (${env})`;
}

export function otpauthUri(account: string, secret: string, issuer: string): string {
  const label = encodeURIComponent(`${issuer}:${account}`);
  const query = new URLSearchParams({
    secret, issuer, algorithm: "SHA1", digits: String(TOTP_DIGITS), period: String(TOTP_PERIOD_S),
  });
  return `otpauth://totp/${label}?${query.toString()}`;
}

/** The setup key in groups of four ("ABCD EFGH ...") for typing it by hand. */
export function groupedKey(secret: string): string {
  return (secret.match(/.{1,4}/g) ?? []).join(" ");
}

export interface QrDrawing {
  /** Width and height in modules, quiet zone included. */
  size: number;
  /** One SVG path: a 1x1 square per dark module ("M x y h1 v1 h-1 z"). */
  path: string;
}

/** The QR code of `text` (error correction M, 4-module quiet zone) as one SVG path. */
export function qrDrawing(text: string): QrDrawing {
  const { data, size } = encode(text, { ecc: "M", border: 4 });
  const parts: string[] = [];
  for (let y = 0; y < data.length; y++) {
    const row = data[y];
    for (let x = 0; x < row.length; x++) if (row[x]) parts.push(`M${x} ${y}h1v1h-1z`);
  }
  return { size: data.length || size, path: parts.join("") };
}
