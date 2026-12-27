// app/admin/ai-gateway/guide.ts — AA-804: the Guide tab of Platform › AI & spend › AI providers (/admin/ai-gateway).
//
// A plain-words guide for admin staff and the business owner: what the page is for, how to read each column and
// status, how to follow one job's calls (the Trace drawer), and what the page cannot show yet. A kit GuideContent
// (app/_kit/guideContent.ts) rendered by the kit GuidePanel. This is the English original; guide.vi.ts is its
// Vietnamese twin (same section ids). Change this file first, then the twin in the same PR.
//
// Facts come from the code at the time of writing: api/services/ai_gateway.py (sources, statuses, windows, caps),
// api/services/ai_gateway_calls.py, ProvidersTab.tsx, RoutingTab.tsx, ModelsTab.tsx, BudgetsTab.tsx, CallsTab.tsx,
// TraceDrawer.tsx and the *.messages.ts files. Terms in `uiLabels` blocks are the page's own words, verbatim:
// lib/guides.test.mjs fails when the page stops printing one. Public repo: no ids or account numbers.
// Data only (the type import is erased), so node --test loads it directly.

import type { GuideContent } from "../../_kit/guideContent";

export const AI_GATEWAY_GUIDE: GuideContent = {
  title: "How to use the AI gateway",
  intro: "One page for every paid AI and data source. Read it to answer four questions: is each source answering, "
    + "what did it cost, which model does each stage use, and is anything close to a limit.",
  sections: [
    {
      id: "purpose",
      heading: "What this page is for",
      blocks: [
        { kind: "paragraph", text: "The platform pays several outside services: the language models (through AWS "
          + "Bedrock or a vendor API), Jev for yes / no decisions, DataForSEO for search data and Geoapify for place "
          + "coordinates. The partner CRM's own AI calls and its personal-data check (Bedrock Guardrails) are listed "
          + "too, and so are TripPlanner's maps (Mapbox), which run on a free tier. This page shows all of them side "
          + "by side." },
        { kind: "paragraph", text: "Every number comes from our own logs and stored balance checks; opening the page "
          + "calls no provider and costs nothing. Above the tabs, the budget strip lists the day and month budgets "
          + "with their period, spent, cap, percent and state; a bell warning opens the line it is about. "
          + "The page has five tabs: Providers "
          + "(health, spend and balance, plus the connection settings and the Jev credit ledger), Routes (Routing: which "
          + "model each stage uses; Route control: the order of models and providers, presets and versions; Trace: every "
          + "attempt of one request, the share served by each fallback rung, the route alerts; and this Guide), Models & "
          + "trials (the model catalog and the shadow comparisons), Budgets (every spending cap, the app profiles and "
          + "TripPlanner's caps) and Calls (every logged call, one by one, and the batches). Settings › LLM Models, "
          + "Settings › Jev Credit and Cost Operations › Budgets moved here; their old links open the right tab. The "
          + "spend totals by tenant, model and market stay on Spend, in its AI & data spend tab." },
      ],
    },
    {
      id: "tiles",
      heading: "The three tiles",
      blocks: [
        { kind: "terms", uiLabels: true, items: [
          { term: "Spend this month", text: "Every logged paid call since the first of the month (UTC), all sources "
            + "together." },
          { term: "Spend today", text: "The same since midnight UTC. Daily caps reset at that moment." },
          { term: "Need a look", text: "How many sources are not OK and not switched off. Zero means all fine." },
        ] },
      ],
    },
    {
      id: "columns",
      heading: "How to read a row",
      blocks: [
        { kind: "terms", uiLabels: true, items: [
          { term: "App profiles", text: "On the Budgets tab. The AI switch of each app (CIS, TripPlanner, Partner CRM, "
            + "AA-Booking). AI off: every AI call of that app is refused before it is sent, with a 0 USD refused row on the Calls tab, "
            + "and its jobs wait until AI is back on. The card also keeps each app's bulk pause, default daily budget "
            + "and what the app shows when AI is unavailable. CIS, TripPlanner (within 20 seconds) and the Partner CRM "
            + "act on the switch; TripPlanner and the CRM also stop at their default daily budget, and TripPlanner's "
            + "80 % and 100 % alerts reach the bell and the ops e-mail. A Partner CRM change is sent to the CRM first "
            + "(it needs the CRM platform admin group). Switching off needs a reason and is audited." },
          { term: "LLM connections", text: "One row per way the platform reaches a model, for example Bedrock in an "
            + "AWS account (shown by its account number) or the OpenAI API. The partner CRM's AI calls have one row "
            + "of their own, read from the CRM with your staff sign-in; they are switched in the CRM, not here." },
          { term: "Decisions (Jev)", text: "Jev's row. Its balance is an estimate: the top-ups recorded in Jev credit "
            + "minus the spend we logged, because Jev has no balance service." },
          { term: "Data providers", text: "DataForSEO (balance from the daily check), Geoapify (credits used "
            + "today against the daily limit; the limit resets each UTC day) and Mapbox for TripPlanner's maps (free "
            + "tier, nothing logged: its row links to the Mapbox console)." },
          { term: "Guards", text: "Bedrock Guardrails, which finds personal data in the partner CRM's text before a "
            + "model sees it. Its calls and cost come from the CRM's log." },
          { term: "Errors · latency", text: "For the last 24 hours and the last 7 days: how many calls reached the "
            + "provider, the share that failed (an error, an answer cut short or a billed but unusable answer), and "
            + "the answer time: p50 is the typical call, p95 the slowest one in twenty. Calls our own guard or a switch "
            + "refused before sending are counted apart and are not errors. Geoapify's answer time is the mean time per "
            + "request of each batch (batches before 02/11/2026 have none). The "
            + "partner CRM rows come from the CRM's daily totals: today (UTC) and the last 7 days, refusals counted as "
            + "failures, no answer time." },
          { term: "Health", text: "For a connection: when it last answered and the last error type. For Jev: calls "
            + "and errors of the last 24 hours and the mean answer time." },
          { term: "Budget", text: "The monthly budget of a connection and the daily cap of its provider, with how "
            + "much is used. A hard stop blocks further calls at the cap; alert only just warns." },
          { term: "Balance / credits", text: "What is left with the provider, or today's credits for Geoapify." },
          { term: "Warm path · Claude stages", text: "The Anthropic API: the independent way to Claude when the AWS "
            + "account that runs it is blocked. Used only when it is switched on, funded and on a stage's route." },
          { term: "Warm path · GPT stages", text: "The OpenAI API: the same for the GPT judge stages." },
          { term: "Failure domain:", text: "Who can block this row: the kind of service, the account and the data "
            + "scope. Two rows in the same domain fail together; a fallback helps only in another domain." },
          { term: "Access:", text: "What the last call or probe said: answering, access denied, no credit left, no "
            + "key set up, or not checked yet." },
          { term: "Last probe", text: "When the daily health probe last called this row (never probed until the "
            + "probe is switched on)." },
        ] },
      ],
    },
    {
      id: "statuses",
      heading: "Statuses",
      blocks: [
        { kind: "terms", uiLabels: true, items: [
          { term: "OK", text: "Answering, nothing near a limit." },
          { term: "Degraded", text: "Answering, but recent calls failed (for Jev: most calls of the last 24 hours)." },
          { term: "Circuit open", text: "Several calls in a row failed, so the gateway skips this connection for a "
            + "while and uses the next route. It retries by itself." },
          { term: "Low", text: "The balance is below its alert threshold, or over 80 % of today's credits are used." },
          { term: "Cap reached", text: "A budget, the balance or today's credits are used up. Calls stop or fall back "
            + "until the cap is raised or the period ends." },
          { term: "Off", text: "Switched off on purpose. Not counted as a problem." },
          { term: "No recent calls", text: "An LLM connection, or a partner CRM row, with no answered call in the last "
            + "24 hours. Nothing is known to be wrong; the Routing tab uses the same words." },
          { term: "Unknown", text: "The source could not be read, or no balance or top-up is known yet (Jev, "
            + "DataForSEO). The row says why." },
          { term: "Not logged", text: "A source we list but do not log (Mapbox). Not counted as a problem." },
        ] },
      ],
    },
    {
      id: "views",
      heading: "Inside the Providers tab",
      blocks: [
        { kind: "terms", uiLabels: true, items: [
          { term: "Overview", text: "The read-only list above: one row per paid source." },
          { term: "Connections", text: "Switch an LLM connection on or off, change its timeout, retries, limits "
            + "and monthly budget, and send one small test call. The secret name and the base URL are shown but not "
            + "edited here: they change only through a reviewed migration." },
          { term: "Jev credit", text: "Record each Jev top-up by hand (Jev has no balance service), see the "
            + "estimated credit left, and send test alerts." },
          { term: "Credit", text: "The same for the OpenAI and Anthropic APIs: record the balance read on the "
            + "provider's console and each top-up, see the estimated balance (the newest balance read plus the "
            + "top-ups after it, minus the spend logged since) and set the alert threshold. Below it, admins get "
            + "one bell and one e-mail a day." },
        ] },
        { kind: "control", label: "Switch off", does: "Switches Jev, DataForSEO or Geoapify off (or back on with "
          + "Switch on), after a confirm. While off, nothing is sent to it: each refused call is logged at zero cost, "
          + "Jev answers as if it were down and a DataForSEO or geocoding run stops. Jev and DataForSEO see the "
          + "change within a minute; a geocoding job reads it when it starts.",
          cost: "Free. Switching off saves the calls; switching on brings back their usual price.",
          when: "The provider misbehaves, its credit must not be spent, or a test needs it off." },
        { kind: "control", label: "Re-queue refused jobs", does: "Checks first which failed jobs of the last 14 days "
          + "stopped because a provider refused an account, shows the numbers, and only after you confirm puts them "
          + "back in the queue with a fresh set of attempts, one batch of 50 at a time (Check the next batch for the rest). "
          + "Jobs whose connection is still refused stay failed.",
          cost: "The check is free; the re-queued jobs run and cost what they cost the first time.",
          when: "An account that was blocked answers again (its row is OK)." },
      ],
    },
    {
      id: "routing",
      heading: "Routing: which model each stage uses",
      blocks: [
        { kind: "paragraph", text: "One row per stage of the pipeline. The primary model answers first; the fallback "
          + "chain is tried in order when it fails; a shadow model runs a second call on a share of calls only to "
          + "compare (it doubles the cost of those calls). The LLM availability card on top says whether the models "
          + "answered recently, and the Jev questions per stage are listed at the bottom." },
        { kind: "terms", uiLabels: true, items: [
          { term: "Fallback in another failure domain", text: "If the account of the first model is blocked, the stage "
            + "can still run on a model in another failure domain." },
          { term: "No fallback in another failure domain", text: "Every usable model of the route sits in one failure "
            + "domain, or none can run now: one blocked account stops the stage. A report only: nothing is changed." },
          { term: "Answering", text: "Real calls were answered recently. When a connection's circuit is open the badge "
            + "says so too, with the same words as the Providers tab." },
        ] },
        { kind: "control", label: "Save", does: "Saves the primary model of one stage, for every call of that stage.",
          cost: "Free to save; the next calls run on the new model at its price.",
          when: "A model is retired, refused, or a cheaper one passed its trial." },
        { kind: "control", label: "Save route", does: "Saves the fallback chain and the shadow of one stage.",
          cost: "Free to save; a shadow doubles the cost of the calls it samples.",
          when: "A fallback is missing, or you want to compare a new model on real calls." },
        { kind: "callout", tone: "note", title: "AWS account per stage",
          text: "While every stage runs in the LLM account there is nothing to choose, so the account picker is "
            + "hidden; it shows again only if a stage still routes to another account." },
      ],
    },
    {
      id: "route-control",
      heading: "Route control: chains, provider order, presets and versions",
      blocks: [
        { kind: "paragraph", text: "Route control is where every routing setting is changed without a deploy. A "
          + "stage's chain is its list of models: the first one (the primary) serves the stage, and the next ones take "
          + "over in order when it fails, is refused or reaches its spending cap. One request makes at most six "
          + "attempts in all." },
        { kind: "paragraph", text: "Many models can be reached in more than one way: Claude on AWS (the LLM account) "
          + "or on the Anthropic API, GPT on AWS or on the OpenAI API. The provider order of a model says which way is "
          + "tried first. The order mode says how the gateway walks a chain: same model first (every provider of a "
          + "model, then the next model; the default) or AWS first (every AWS model of the chain, then the vendor "
          + "APIs)." },
        { kind: "flow", steps: ["Change a chain, a provider order or the order mode", "Preview (checked by the "
          + "server, free)", "Review and save (a new version)", "The gateway uses it within about 20 seconds"] },
        { kind: "terms", uiLabels: true, items: [
          { term: "Serves first", text: "The model and provider that would be called first for the stage right now, "
            + "for the change you are making. It reads the live state (switched off, refused or over its cap means "
            + "skipped) and calls no model." },
          { term: "No live model", text: "No model of the chain would be called now. A save that leaves a stage like "
            + "this is refused; a stage that was already like this only shows a warning." },
          { term: "In force", text: "The version the gateway uses now." },
          { term: "Outside the admin", text: "A change made without this page (for example a database migration), "
            + "recorded as its own version before the next change from the admin." },
        ] },
        { kind: "subheading", text: "Rules the server checks on every save" },
        { kind: "list", items: [
          "A judge never uses a model of the writers' family (it would mark its own work).",
          "The two sides of a check pair (place cards, place duplicates) use models of different makers.",
          "A chain makes at most six attempts per request, counting every provider of every model.",
          "Every stage keeps at least one model that would be called now.",
          "A stage that may not leave AWS cannot get a model reached only through a vendor API, and such a model "
            + "stays at the end of a chain (or right behind the same model on AWS).",
        ] },
        { kind: "paragraph", text: "A rule that was already broken before your change is shown as a warning, so it "
          + "never blocks an unrelated change. A writer or judge stage that gets a new chain, or that a provider "
          + "order, preset or order mode change moves to another model or provider, needs the eval run that backs "
          + "it, or a break-glass reason (which also alerts the admins), as on the Routing tab." },
        { kind: "control", label: "Prefer Anthropic API for Claude (sponsored)", does: "Puts the Anthropic API "
          + "first for every Claude model and sets the order mode to same model first. Chains do not change.",
          cost: "Free to apply; Claude calls then bill on the Anthropic API key while its connection is on.",
          when: "The Anthropic API is sponsored or cheaper than AWS." },
        { kind: "control", label: "Prefer AWS", does: "Puts the AWS providers first for every model. The order mode "
          + "and the chains do not change.", cost: "Free to apply.",
          when: "The vendor APIs should only be the last resort again." },
        { kind: "control", label: "Review and save", does: "Shows every change, the rule errors and warnings, then "
          + "saves them as one new version with your note.", cost: "Free; the next calls use the new routes.",
          avoid: "The preview lists an error: fix it first." },
        { kind: "control", label: "Revert", does: "Restores the chains, provider order and order mode of an earlier "
          + "version as a new version (the history keeps every step).", cost: "Free.",
          when: "A change made things worse." },
        { kind: "callout", tone: "note", title: "What a version holds",
          text: "The order mode, every stage's chain and every model's provider order. The shadow model, the stage "
            + "switch, the data scopes and the spending caps keep their own controls and are not changed by a revert. "
            + "Every model call records the version that was in force." },
      ],
    },
    {
      id: "models",
      heading: "Models & trials",
      blocks: [
        { kind: "paragraph", text: "The model catalog lists every model the platform can call, with its vendor, where "
          + "it runs and its price. Prices are view-only: they change only through a reviewed configuration change. "
          + "A model can be switched on or off; one with no price cannot be switched on." },
        { kind: "paragraph", text: "The shadow comparisons show, per stage, how often the shadow model agreed with the "
          + "primary, the score gap, the cost per call and the shadow's answer time, each with its sample size." },
        { kind: "paragraph", text: "Experiments (read-only) lists the prompt versions on record (a short fingerprint, "
          + "never the prompt text) and the newest evaluation runs: what was compared, on how many tours, the verdict "
          + "and the cost. Runs are started by the team, not from this page." },
      ],
    },
    {
      id: "budgets",
      heading: "Budgets: every spending cap",
      blocks: [
        { kind: "terms", uiLabels: true, items: [
          { term: "Provider daily caps", text: "The most one provider may cost in a UTC day across the whole "
            + "platform." },
          { term: "Job caps", text: "Caps of one kind of job, per run and per day. Spent today is measured the way "
            + "the guard measures it: the whole provider's day for most jobs, this job kind only for the few jobs "
            + "capped on their own spend (the line under the figure says which)." },
          { term: "LLM connection budgets", text: "The monthly budget of each connection; edit it in Providers › "
            + "Connections." },
          { term: "Tenant AI budgets", text: "The monthly AI budget of each tenant that has one, with this month's spend "
            + "and state. Set or change it on the tenant (Tenants › the tenant › Cost). Staff only. Stored and shown "
            + "now; holding new jobs at the approval level comes with the gateway check." },
          { term: "Central LLM caps", text: "Caps on every model call of one scope, whatever provider answers: the "
            + "whole app, one stage, one kind of job (also per job run), the eval runs or the ad-hoc scripts; per day "
            + "and per month. Checked before each call: a cap that stops refuses the call before anything is sent "
            + "(a zero-cost refused row in Calls). New caps start alert only; on Dev they stay alert only." },
          { term: "Coverage per call site", text: "One line per stage that calls a model, with the central caps it is "
            + "under, the kinds of job that called it, and its spend. A line with no central cap is still capped by "
            + "its connection's monthly budget." },
          { term: "Stops at the cap", text: "The run ends when the next call would pass the cap." },
          { term: "Alert only", text: "Never stops; an admin alert goes out at the alert %." },
        ] },
        { kind: "control", label: "Add a cap", does: "Creates a provider-wide or a job cap.",
          cost: "Free.", when: "A paid source shows No in the coverage list." },
        { kind: "control", label: "Add a central cap", does: "Creates a cap on every model call of one scope; Remove "
            + "in its editor drops it.",
          cost: "Free.", when: "A call site shows no central cap and its spend should ring a bell." },
      ],
    },
    {
      id: "calls",
      heading: "Calls: every logged call, one by one",
      blocks: [
        { kind: "paragraph", text: "The newest call first: each model attempt (a refused attempt too, at zero cost, "
          + "with the reason class under its outcome), each Jev verdict, each DataForSEO and geocoder request, and "
          + "the partner CRM's own AI calls. The CRM rows need your staff sign-in; when they cannot be read the tab "
          + "says why and gives the CRM's totals instead, counted over whole UTC days (so they can reach "
          + "further back than the period)." },
        { kind: "terms", uiLabels: true, items: [
          { term: "Period", text: "How far back the list reaches; the last 24 hours unless you pick another." },
          { term: "Log", text: "Which log a row comes from: LLM, Jev, DataForSEO, Geocoder or CRM." },
          { term: "Outcome", text: "answered, refused (the provider or our own guard said no, nothing billed), error, "
            + "cut short (the answer hit its length limit) or billed, unusable." },
          { term: "Latency of the listed calls", text: "One bar per call on screen, red when refused or failed, with "
            + "the median, the slowest 5 % and the slowest call." },
          { term: "Only this job", text: "Keeps the rows of that row's job; Clear removes the filter." },
        ] },
        { kind: "control", label: "Load older calls", does: "Adds the next 100 older rows of the period.",
          cost: "Free: it reads our logs." },
      ],
    },
    {
      id: "trace",
      heading: "Follow one job's or one tour's calls (Trace)",
      blocks: [
        { kind: "flow", steps: ["Jobs", "Click a job", "Open trace", "Read the calls in time order"] },
        { kind: "paragraph", text: "The trace lists every logged paid call of the job: model calls, Jev decisions, "
          + "DataForSEO requests and geocoder requests, with when, what, the outcome, the cost and the answer time, "
          + "as a Timeline (default) or a Table. The top line gives the totals per log. A tour's trace (Master "
          + "Content › a tour › Open AI trace) gathers every job of that tour and every call marked with it; the "
          + "Jev decisions page links each verdict's job the same way." },
        { kind: "control", label: "Open trace", does: "Opens this page with the job's trace drawer.",
          cost: "Free: it reads our logs.", when: "A job cost more than expected, or failed and you want to see which "
            + "call went wrong." },
        { kind: "control", label: "Refresh", does: "Reads every source again.", cost: "Free." },
      ],
    },
    {
      id: "limits",
      heading: "What the page cannot show yet",
      blocks: [
        { kind: "callout", tone: "warning", title: "Calls before 31 Oct 2026",
          text: "Calls logged before 31 Oct 2026 have no outcome or answer time, and a refused attempt from before "
            + "that date was not logged at all. Since then every attempt has its row, a refused one at zero cost." },
        { kind: "list", items: [
          "TripPlanner's model calls show from the shared log; its per-stage caps are on Spend › AI & data "
            + "spend and the Apps board.",
          "Mapbox writes no log: its row has no spend or answer times; read its usage on the Mapbox console.",
          "The partner CRM's rows need your staff sign-in. They read the CRM's daily totals only (whole UTC days, no "
            + "answer time); single CRM calls are on the Calls tab.",
          "Trial runs of new models (quick test, judge check, compare) are not on the Models & trials tab yet.",
          "Spend is what we logged at our prices. The AWS bill can differ slightly; Spend shows the bill.",
        ] },
      ],
    },
  ],
  glossary: [
    { term: "Connection", text: "One way to reach a model provider: an AWS account with Bedrock, or a vendor API key." },
    { term: "Gateway", text: "The shared code every model call goes through; it picks the route, logs the call and "
      + "enforces the budgets." },
    { term: "Daily cap", text: "The most a provider may cost in one UTC day across the whole platform." },
    { term: "Trace", text: "All the logged paid calls of one job, in time order." },
    { term: "Fallback", text: "The next model a stage tries when its primary fails." },
    { term: "Chain", text: "The ordered list of models a stage tries: the primary, then its fallbacks." },
    { term: "Provider order", text: "Which provider of the same model is tried first (AWS or the vendor API)." },
    { term: "Route version", text: "One saved state of every chain, provider order and the order mode." },
    { term: "Shadow", text: "A second model that answers the same call only to be compared; its answer is never used." },
  ],
};
