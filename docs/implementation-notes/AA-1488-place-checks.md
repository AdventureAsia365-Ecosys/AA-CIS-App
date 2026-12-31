# AA-1488 — the tour sync check says what a new tour still lacks

Session S329 (lane l6), agent Claude Code. PR 2 of the places slice; PR 1 is the name rule (`AA-1488-places.md`).

## Decisions

- **`tour_not_on_planner_map` copies TripPlanner's rule** (AA-TripPlanner-Web `backend/browse/routes.py` `tour_route`,
  read on 31/12/2026): the graph way and the places way, each at half of the days. CIS cannot import it, so the 0.5 is a
  named copy of `PLACES_MIN_DAY_SHARE`, not a setting: a second value here would make the check lie.
- **`tour_without_own_photo`** counts a photo only when it is `matched`.
- **`tour_without_route`**: `routes_of_todays_moments` finds a journey that differs from today's moments, but says nothing
  when the moments themselves give none. The new check looks at the facts: two days and two places, no journey.
- **Hubs**: that check did not compare them, so it now does, as far as one statement can: the hub name on the journey is
  the hub's, and one tour sits in one hub. Which tours form a family is decided in code and is not repeated in SQL.
- **No `atoms_without_vector`**: vectors are made by the ranking only for the facts of a moment that has questions to match
  (`services/acp_contract/atom_ranking.py`, `precompute_question_landings`; the same batch in `land_questions_for_segment`). A coverage
  of about 45 % follows from that, so the check would list tours with nothing wrong.

## Changed

- `services/tour_sync/checks/{places,photos,text}.py`. The page, the API and the nightly run read the registry, so nothing
  else has to be registered.
- Test helpers: the sync check test database now has `geo.tour_place.embedding`; the Dev-sized catalogue got places, a
  graph and stored browse places.

## Tradeoffs

- The planner rule lives in two repos. When TripPlanner changes it, this check must follow.
- `routes_of_todays_moments` is must-be-zero. A hub that somebody renames makes it differ until the next recompute.

## Should know

- On a Dev-sized catalogue (1,000 tours, 15,000 places, local throwaway Postgres) the map check took 0.13 s, the route
  check with hubs 0.19 s, the other two under 0.11 s. `geo.tour_place` is read once, in one scan.
