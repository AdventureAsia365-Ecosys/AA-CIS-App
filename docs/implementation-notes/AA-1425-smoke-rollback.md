# AA-1425: smoke rollback and Spot interruptions

## Decisions

- A red smoke after a deploy can mean a bad build or a task that Fargate Spot reclaimed. The rollback is held back only
  when every stopped task of the deployed revision was a Spot interruption.
- Any other stop reason, or a failed lookup, rolls back as before: a bad build must not stay live.

## Changed

- `.github/scripts/ecs_smoke_rollback.py` prints the `stoppedReason` of each stopped task of the deployed revision and
  refuses with `spot_interruption` (exit 3, nothing changed) in the Spot-only case.
- `.github/scripts/test_ecs_smoke_rollback.py`: Spot only, crash, crash next to Spot, lookup failure.

## Tradeoffs

- A bad build whose only stopped task was reclaimed by Spot is kept. The smoke stays red, so the run still shows it.

## Should know

- The two files are the same, byte for byte, in AA-CIS-App, AA-Booking, AA-Partner and AA-TripPlanner-Web. Change all
  four in one wave.
