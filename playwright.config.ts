import { defineConfig, devices } from '@playwright/test';

// AA-732: three projects.
//   • "chromium" — the legacy live-verify specs (everything under tests/e2e except the smoke dir).
//     Unchanged behaviour; it never runs the smoke setup, so legacy runs never log in.
//   • "smoke-setup" — a smoke-only setup project (tests/e2e/smoke/*.setup.ts) that signs the staff smoke
//     account in once and writes tests/e2e/.auth/admin-state.json. AA-816 S2 path: in CI it is the Cognito E2E
//     user (E2ECOGNITO=1, email code from the mailbox), so no retries (a retry asks for another code) and no
//     automatic screenshots or traces (the code page could be captured).
//   • "smoke" — the AUTHENTICATED UI smoke (tests/e2e/smoke/*.spec.ts tagged @staff). It `dependencies` on
//     "smoke-setup", so the sign-in runs once before the page tests, which then load that storageState and each
//     run independently. Runs only on the Cognito callback host (ui-smoke.yml staff job).
//   • "smoke-public" (AA-816 S2 path) — every smoke spec WITHOUT the @staff tag: no session, no setup. The staff
//     job runs it too, on the production host after each deploy (deploy-admin-dev.yml).
// AA-979: the tenant portal smoke (projects "smoke-portal-setup" / "smoke-portal", AA-885) moved to AA-Partner
// (e2e/smoke-portal/, e2e/playwright.portal.config.ts) with the portal itself.
// AA-816 (E1): one more, for the real Cognito email-code sign-in:
//   • "cognito" — tests/e2e/cognito/*.spec.ts, always against the production admin host (the only
//     registered callback). Out of every other project; the sign-in test itself skips unless E2ECOGNITO=1
//     (set only by .github/workflows/e2e-cognito.yml), so a plain `playwright test` never signs in. The
//     MIME parser unit test in the same folder needs nothing. No retries (a retry asks for another code),
//     no automatic screenshots or traces (the code page could be captured); the spec takes its own.
// S292: one more, "admin-routes" — every admin page rendered as the administrator on a stub API (see below).
// AA-1229: one more, "kit-pixels" — the kit gallery's committed pixel baselines (see below; tests/e2e/visual/kit-pixels.sh).
// AA-816 A10b (S252, root ADR 0006a A10b): one more, agent-only:
//   • "admin-evidence" — tests/e2e/admin-evidence/*.spec.ts, the Dev-only E2E CIS admin (e2e-cis-admin@) signs in on
//     the production admin host and screenshots the admin-only pages. Skipped unless E2EADMIN=1, which no workflow
//     sets (unit guard tests/unit/test_aa816_e2e_cis_admin.py); its code mail is readable only by the admin profile,
//     so the orchestrator runs it locally with AWS_PROFILE=aa365-sso. Same hygiene as "cognito".
// AA-1229: the kit pixel spec runs only in its own project (kit-pixels), never in the visual-* captures.
const KIT_PIXELS_SPEC = /visual\/kit-pixels\.spec\.ts$/;
const KIT_PIXELS_PROJECT = {
  testMatch: KIT_PIXELS_SPEC,
  retries: 0,
  timeout: 180000,
  snapshotPathTemplate: '{testDir}/visual/kit-baselines/{arg}{ext}',
  use: {
    ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1,
    reducedMotion: 'reduce' as const, timezoneId: 'UTC', locale: 'en-US',
    screenshot: 'off' as const, trace: 'off' as const, video: 'off' as const,
  },
};

export default defineConfig({
  testDir: './tests/e2e',
  timeout: 60000,
  retries: 1,
  workers: 1, // Sequential — avoid auth conflicts

  use: {
    baseURL: process.env.BASE_URL || 'http://localhost:3001',
    headless: true,
    screenshot: 'only-on-failure',
    video: 'off',
  },

  projects: [
    {
      name: 'chromium',
      testIgnore: /(smoke|cognito|admin-evidence|admin-routes|visual|ux-measure)\//,
      use: { ...devices['Desktop Chrome'] },
    },
    {
      name: 'smoke-setup',
      testMatch: /smoke\/.*\.setup\.ts$/,
      retries: 0,
      timeout: 180000,
      use: { ...devices['Desktop Chrome'], screenshot: 'off', trace: 'off', video: 'off' },
    },
    {
      name: 'smoke',
      testMatch: /smoke\/.*\.spec\.ts$/,
      grep: /@staff/,
      dependencies: ['smoke-setup'],
      use: { ...devices['Desktop Chrome'] },
    },
    {
      name: 'smoke-public',
      testMatch: /smoke\/.*\.spec\.ts$/,
      grepInvert: /@staff/,
      use: { ...devices['Desktop Chrome'] },
    },
    // AA-1008 (root ADR 0016 decision 9) — the visual run (tests/e2e/visual, .github/workflows/visual.yml): every
    // selected page at 1440 x 900 and 390 x 844, light and dark. visual-1440 / visual-390 run without a session
    // (VISUAL_AUTH=public: the per-PR `next start` run and the public pages after a deploy); visual-staff-* load the
    // smoke setup's Cognito session (VISUAL_AUTH=staff, after the production deploy only). Scrollbars are on (lesson
    // S239: headless hides them, so a frame that fits by 2px would pass here and scroll on a real screen).
    ...(['1440', '390'] as const).flatMap((vp) => {
      const viewport = vp === '1440' ? { width: 1440, height: 900 } : { width: 390, height: 844 };
      const mobile = vp === '390' ? { deviceScaleFactor: 2, isMobile: true, hasTouch: true } : {};
      const use = {
        ...devices['Desktop Chrome'], viewport, ...mobile, reducedMotion: 'reduce' as const,
        screenshot: 'off' as const, trace: 'off' as const, video: 'off' as const,
        launchOptions: { ignoreDefaultArgs: ['--hide-scrollbars'] },
      };
      return [
        { name: `visual-${vp}`, testMatch: /visual\/.*\.spec\.ts$/, testIgnore: KIT_PIXELS_SPEC, retries: 0, timeout: 120000, use },
        {
          name: `visual-staff-${vp}`, testMatch: /visual\/.*\.spec\.ts$/, testIgnore: KIT_PIXELS_SPEC, retries: 0,
          timeout: 120000, use, dependencies: ['smoke-setup'],
        },
      ];
    }),
    // AA-1229 (root ADR 0016 decision 9) — the kit gallery pixel baselines (tests/e2e/visual/kit-pixels.spec.ts): every
    // gallery entry and opened state at 1440 x 900, light and dark, compared with the committed PNGs in
    // tests/e2e/visual/kit-baselines/. Only through tests/e2e/visual/kit-pixels.sh, which renders inside the pinned
    // mcr.microsoft.com/playwright image (the same fonts and Chromium on every machine and in CI); the spec skips
    // itself without KIT_PIXELS=1. Fixed UTC clock zone and en-US locale (the demo dates), scrollbars hidden (pixels,
    // not overflow: the visual-* projects measure that), no retries (a flaky pixel is a finding).
    // The SELF-TESTS (planted changes that must be caught) run as their own project with their own outputDir, so their
    // expected actual / diff PNGs never mix with a real failure's (the CI artifact uploads tests/e2e/results/kit-pixels).
    { ...KIT_PIXELS_PROJECT, name: 'kit-pixels', grepInvert: /SELF-TEST/, outputDir: 'tests/e2e/results/kit-pixels' },
    { ...KIT_PIXELS_PROJECT, name: 'kit-pixels-selftest', grep: /SELF-TEST/, outputDir: 'tests/e2e/results/kit-pixels-selftest' },
    // S292 (follow-up of the S291 hotfix) — the admin route check (tests/e2e/admin-routes, .github/workflows/
    // admin-routes.yml): every admin page the administrator may open, on the runner's own `next start` with the CIS API
    // replaced by tests/e2e/admin-routes/stub-api.mjs and an unsigned stand-in session only the stub accepts (no real
    // credential). Parallel inside the file (each page is independent); no retries (a flaky page is a finding).
    {
      name: 'admin-routes',
      testMatch: /admin-routes\/.*\.spec\.ts$/,
      retries: 0,
      timeout: 60000,
      use: { ...devices['Desktop Chrome'], screenshot: 'only-on-failure', trace: 'off', video: 'off' },
    },
    {
      name: 'cognito',
      testMatch: /cognito\/.*\.spec\.ts$/,
      retries: 0,
      timeout: 180000,
      use: {
        ...devices['Desktop Chrome'],
        baseURL: 'https://aa-cis.lumiguides.it.com',
        screenshot: 'off',
        trace: 'off',
        video: 'off',
      },
    },
    // AA-1299 (S309 decision D11) — the UX measurement (tests/e2e/ux-measure, .github/workflows/ux-measure.yml): the main
    // staff journeys walked on the deployed admin as the read-only E2E content account, clicks and time per step
    // counted (ux-measure/journey.ts) into tests/e2e/results/ux-measure/*.json + .md, the input of the root per-release
    // table (tools/ux/ux_report.py). Signed in by the smoke setup (E2ECOGNITO=1 + the read-only mailbox role, main only).
    // No retries (a failed walk is kept in the file as a failed run), one worker, en-US (the selectors read English).
    {
      name: 'ux-measure',
      testMatch: /ux-measure\/.*\.spec\.ts$/,
      dependencies: ['smoke-setup'],
      retries: 0,
      timeout: 240000,
      use: {
        ...devices['Desktop Chrome'], locale: 'en-US', viewport: { width: 1440, height: 900 },
        screenshot: 'off', trace: 'off', video: 'off',
      },
    },
    {
      name: 'admin-evidence',
      testMatch: /admin-evidence\/.*\.spec\.ts$/,
      retries: 0,
      timeout: 300000,
      use: {
        ...devices['Desktop Chrome'],
        baseURL: 'https://aa-cis.lumiguides.it.com',
        screenshot: 'off',
        trace: 'off',
        video: 'off',
      },
    },
  ],

  reporter: [
    ['list'],
    ['html', { outputFolder: 'tests/e2e/results/smoke/playwright-report', open: 'never' }],
    ['json', { outputFile: 'tests/e2e/results/report.json' }],
  ],
});
