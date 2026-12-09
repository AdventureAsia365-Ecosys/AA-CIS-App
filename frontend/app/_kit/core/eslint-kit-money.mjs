// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/eslint-kit-money.mjs — eslint-kit rule 15 `no-raw-money` (AA-1248, S300 UI audit P2-14), kept in its own
// file so eslint-kit.mjs stays under the file-size limit. Dependency-free ESTree visitors, vendored with the core.
//
// Money is shown through one rule: the kit Money, formatMoney / formatUsd or useFormat().formatUsd (core/format.ts; the
// forms "cents" in tables, "whole" in tiles, "unit" for a price per call). The rule refuses money made by hand:
//   - a "$" right before an interpolation (`$${n}`) or concatenated to a value ("$" + n);
//   - toFixed() / toLocaleString() / toPrecision() on a value whose name says money (usd, cost, price, amount, spend,
//     budget, fee, revenue, margin, money, dollar; not pct, percent, ratio, share, count, tokens, calls), or followed
//     by " USD";
//   - Intl.NumberFormat / toLocaleString with `style: "currency"`;
//   - a local money formatter: a function named usd, fmtUsd, formatUsd, fmtUsd2, toUsd, fmtMoney, formatPrice, fmtCost…

const NUMBER_TO_TEXT = new Set(["toFixed", "toLocaleString", "toPrecision"]);
const FORMATTER = /^(?:(?:fmt|format|to)?usd\d*|(?:fmt|format)(?:usd|money|price|cost|amount|dollars?)\w*)$/i;
const MONEY_NAME = /usd|cost|price|amount|spend|budget|fee|revenue|margin|money|dollar/i;
const NOT_MONEY = /pct|percent|ratio|share|count|tokens|calls|_n$|ms$/i;

/** The node under a TypeScript wrapper or an optional chain. */
function unwrap(n) {
  const wrapped = n && (n.type === "ChainExpression" || n.type === "TSNonNullExpression" || n.type === "TSAsExpression");
  return wrapped ? unwrap(n.expression) : n;
}

/** The name a value is read from: `x`, `r.cost_usd`, `Number(r.cost_usd)`, `(a ?? 0)`; "" when none. */
function valueName(n) {
  const e = unwrap(n);
  if (!e) return "";
  if (e.type === "Identifier") return e.name;
  if (e.type === "MemberExpression") {
    return !e.computed && e.property.type === "Identifier" ? e.property.name : valueName(e.object);
  }
  if (e.type === "CallExpression" && e.arguments.length >= 1) return valueName(e.arguments[0]);
  if (e.type === "LogicalExpression") return valueName(e.left);
  return "";
}

/** The plain property name of a non-computed member callee (`x.toFixed` -> "toFixed"), else "". */
function memberName(callee) {
  const c = unwrap(callee);
  return c && c.type === "MemberExpression" && !c.computed && c.property.type === "Identifier" ? c.property.name : "";
}

/** `x.toFixed(…)` / `x.toLocaleString(…)` / `x.toPrecision(…)`: the receiver node, else null. */
function numberToText(n) {
  const e = unwrap(n);
  if (!e || e.type !== "CallExpression") return null;
  return NUMBER_TO_TEXT.has(memberName(e.callee)) ? unwrap(e.callee).object : null;
}

function isMoneyName(name) {
  return !!name && MONEY_NAME.test(name) && !NOT_MONEY.test(name);
}

function isStyleCurrency(p) {
  if (p.type !== "Property" || p.computed) return false;
  const key = p.key.type === "Identifier" ? p.key.name : p.key.value;
  return key === "style" && p.value.type === "Literal" && p.value.value === "currency";
}

function hasCurrencyStyle(args) {
  return args.some((a) => a && a.type === "ObjectExpression" && a.properties.some(isStyleCurrency));
}

/** `Intl.NumberFormat` as a callee. */
function isIntlNumberFormat(callee) {
  const c = unwrap(callee);
  return c.type === "MemberExpression" && !c.computed && c.object.type === "Identifier" && c.object.name === "Intl"
    && memberName(c) === "NumberFormat";
}

const startsWithCode = (text) => /^\s?USD\b/.test(text);
const endsWithDollar = (text) => /\$$/.test(text);

/** Why a call formats money by hand ("toFixed on cost_usd", "style: currency"), or "" when it does not. */
function moneyCallReason(node) {
  const receiver = numberToText(node);
  if (receiver && isMoneyName(valueName(receiver))) return `${memberName(node.callee)} on ${valueName(receiver)}`;
  const currencyCall = memberName(node.callee) === "toLocaleString" || isIntlNumberFormat(node.callee);
  return currencyCall && hasCurrencyStyle(node.arguments) ? "style: currency" : "";
}

/** Rule 15 for eslint-kit.mjs; `kit` names the kit in the message. */
export function noRawMoney(kit) {
  return {
    meta: {
      type: "problem",
      docs: { description: "No money formatted by hand; use the kit Money / formatMoney / formatUsd (one money rule)" },
      messages: {
        kit: "No money formatted by hand ({{what}}): use the kit Money, formatUsd / formatMoney or useFormat().formatUsd, whose form sets the precision (\"cents\" in tables, \"whole\" in tiles, \"unit\" with a unit), from " + `${kit}. (AA-1248)`,
      },
      schema: [],
    },
    create: (context) => {
      const report = (node, what) => context.report({ node, messageId: "kit", data: { what } });
      const checkFormatterName = (node, name) => {
        if (name && FORMATTER.test(name)) report(node, `local formatter ${name}`);
      };
      return {
        TemplateLiteral(node) {
          node.quasis.forEach((q, i) => {
            if (i >= node.expressions.length) return;
            if (endsWithDollar(q.value.cooked ?? q.value.raw)) report(node, "\"$\" before a value");
            const next = node.quasis[i + 1];
            if (startsWithCode(next.value.cooked ?? next.value.raw) && numberToText(node.expressions[i])) {
              report(node, "toFixed / toLocaleString with USD");
            }
          });
        },
        BinaryExpression(node) {
          if (node.operator !== "+") return;
          const { left: l, right: r } = node;
          if (l.type === "Literal" && typeof l.value === "string" && endsWithDollar(l.value) && r.type !== "Literal") {
            report(node, "\"$\" + a value");
          }
          if (r.type === "Literal" && typeof r.value === "string" && startsWithCode(r.value) && numberToText(l)) {
            report(node, "toFixed / toLocaleString with USD");
          }
        },
        CallExpression(node) {
          const why = moneyCallReason(node);
          if (why) report(node, why);
        },
        NewExpression(node) {
          if (isIntlNumberFormat(node.callee) && hasCurrencyStyle(node.arguments)) report(node, "style: currency");
        },
        FunctionDeclaration(node) {
          if (node.id) checkFormatterName(node.id, node.id.name);
        },
        VariableDeclarator(node) {
          const init = unwrap(node.init);
          if (node.id.type === "Identifier" && init
            && (init.type === "ArrowFunctionExpression" || init.type === "FunctionExpression")) {
            checkFormatterName(node.id, node.id.name);
          }
        },
      };
    },
  };
}
