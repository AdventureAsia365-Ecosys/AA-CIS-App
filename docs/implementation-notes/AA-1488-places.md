# AA-1488 — a new tour's place names join the places we already know

Session S329 (lane l6), agent Claude Code. PR 1: the name rule and the run over the `unknown` names. PR 2: the
information checks of the tour sync (`AA-1488-place-checks.md`).

## Decisions

- **Every word of the phrase must be explained** (`services/places/known_names.py`). The rule finds the known name in the
  phrase, then reads the rest as its town ("in <Town>", "<Town> <site>") or as a description of a whole town ("streets
  of", "fishing village of"). A word it cannot explain ends it. So "Colombo Light House" or "Kalpitiya Island" need no
  exception list.
- **The words before "village / town / streets of" are a closed list** (rule `aa1488.2`, after the review): size, age,
  setting and mood ("fishing village of", "bustling streets of"). The first version took any lower-case word, so
  "pottery village of Hoi An" or "train streets of Hanoi" joined the town although each is a place of its own. Before
  "streets", "heart" or "centre" only mood words count: a "historic centre" is the old town.
- **The place must be on the route of every day that uses the name** (`guards.on_route`, the existing 50 / 100 km). One
  name used by two tours far apart may hide two places, so it stays unlinked.
- **No route known: only a town in the phrase decides**, within dedupe's town radius (5 km). A generic name ("Night
  Market") always needs its town; a route of 50 km proves nothing for it.
- **"fortress of Galle" is not Galle, "rock fortress of Sigiriya" is Sigiriya.** A fort of a town is its own site; the
  two-word phrase describes the rock. It is the one phrase named in code.
- **"old town of X", "ancient town of X" stay unlinked**: dedupe already keeps an old town apart from its town.
- **It runs twice in `place_geocode`**: before the paid call, and at the end for the names the run could not place, because
  the towns of a new tour are often located by that same run and only then is there a route.
- **The names that are already `unknown`** go through the existing route and job (`place_relocate`), mode `join_known`.
  A confirm writes only the pairs of the last finished report of the same country and rule version.
- No new limit: the distances are those of `guards.py` and `dedupe.py`.

## Changed

- `services/places/known_names.py` (new: the rule), `services/places/known_join.py` (new: the reads and writes),
  `pipeline.geocode_pending` (`joined_known` in the job result), job `place_relocate`, `POST /admin/places/relocate`.
- After a confirm the job queues `tour_graph_build`, which already queues the photo recheck, the stored browse places and
  the TripPlanner cache purge. Nothing else has to be started.

## Tradeoffs

- Labelled set: 192 public names, 42 A, 47 B, 103 C; 84 right, 0 wrong, 5 missed. It was written together with the rule, so the dry run
  on the live names still has to be read before the confirm.
- Left unlinked on purpose: "traditional village of <Town>" (often a craft village near it), "countryside of <Town>", "surroundings of", "near <Town>", a site more than 5 km from the
  town it is said to be in, spelling variants.

## Should know

- Undo: the audit rows `places.relocate.join_known` hold each name's status, `last_error` and tries as they were. There is
  no undo button; setting a name back also needs its `geo.tour_place` / `geo.tour_day` rows unlinked.
