# Figma variables of the AA UI kit

The JSON files here are made from `frontend/design-tokens/*.json` by `npm run kit:tokens`. Do not edit them.

**One way: code to Figma.** A value changed in Figma does not reach the apps, and the next import overwrites it. To
change a value, change the source JSON ([guide](../../../docs/context/kit-tokens-source.md)).

## What the import needs

- **A paid Figma plan, for the built-in import.** Figma documents variable modes and their JSON import for Professional,
  Education, Organization, Government and Enterprise. On Starter a collection holds one mode (checked 31/12/2026: "Limited
  to 1 modes only").
- **On Starter: the Figma connector.** An agent writes the same variables as three collections, `AA theme light`,
  `AA theme dark` and `AA scale`, with the same names, references and `var(--aa-...)` code syntax. Done once on 31/12/2026
  for the company's token file: 146, 146 and 51 variables, every value equal to the files here. A frame cannot switch
  between light and dark there; choose the variable of the theme.
- **"Can edit" on the Figma file** that gets the variables.

## Import

1. Open the Variables view of the file. Drag in `theme/light.tokens.json` and `theme/dark.tokens.json` together: they
   become one collection with two modes. Name the collection `AA theme` and the modes `light` and `dark`.
2. Drag in `scale/base.tokens.json` on its own. Name that collection `AA scale`.
3. Compare the number of variables with the table below.

Later updates: right-click the mode, choose Import mode, and take the file of that mode. Figma matches by name and type,
so a renamed or removed token leaves its old variable behind: delete it by hand.

## Names and values

- The name is the tier, then the CSS name without `--aa-`: `role/fg-primary` is `--aa-fg-primary`.
- A role that refers to another token stays a reference in Figma.
- `rem` is written in px (1rem = 16 px), milliseconds in seconds, a font stack as its first family.
- `fill-accent-hover` is a `color-mix()` in CSS; Figma gets the mixed colour of each theme.
- Not in Figma, because they are a second value of a token: `--aa-text-lead` from 1024 px (18 px), the reduced-motion
  durations, and `--aa-bg` inside an app shell (use `role/surface-page` for the page canvas there).

## Counts

<!-- kit-tokens:start (written by npm run kit:tokens) -->

| Collection | Modes | Variables |
|---|---|---|
| AA theme | light, dark | 146 |
| AA scale | one | 51 |

Left out (20), because a Figma variable cannot hold them:

| Token | Why |
|---|---|
| `--aa-shadow-sm` | a shadow (in Figma: an effect style) |
| `--aa-shadow-md` | a shadow (in Figma: an effect style) |
| `--aa-shadow-lg` | a shadow (in Figma: an effect style) |
| `--aa-elev-1` | a shadow (in Figma: an effect style) |
| `--aa-elev-2` | a shadow (in Figma: an effect style) |
| `--aa-elev-3` | a shadow (in Figma: an effect style) |
| `--aa-elev-drawer` | a shadow (in Figma: an effect style) |
| `--aa-btn-sheen` | a shadow (in Figma: an effect style) |
| `--aa-btn-lift` | a percentage used in a colour mix |
| `--aa-btn-sink` | a percentage used in a colour mix |
| `--aa-btn-drop` | a percentage used in a colour mix |
| `--aa-btn-drop-far` | a percentage used in a colour mix |
| `--aa-btn-edge` | a percentage used in a colour mix |
| `--aa-text-display` | a fluid size, it follows the window width |
| `--aa-text-h1` | a fluid size, it follows the window width |
| `--aa-text-h2` | a fluid size, it follows the window width |
| `--aa-text-h3` | a fluid size, it follows the window width |
| `--aa-ease-std` | an easing curve |
| `--aa-ease-out` | an easing curve |
| `--aa-ease-in` | an easing curve |

<!-- kit-tokens:end -->
