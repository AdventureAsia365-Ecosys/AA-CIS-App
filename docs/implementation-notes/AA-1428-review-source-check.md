# AA-1428 — Review Queue: the source beside each doubtful sentence, then Keep or Remove (S314, lane l11)

Asked by the tech lead on 17/12/2026: show the original next to the sentence, and say whether the rest of the tour is
rewritten when a sentence is kept or dropped. PR 1 is "see the source and Keep", PR 2 is "Remove, by code only". Rewriting
a sentence with AI is not built (a later PR, after both are used on real tours).

## PR 1: see the source and Keep

### Decisions

- **The usual card has no missing number.** A number the source lacks is its own finding (`UNSUPPORTED_NUMBER`), so the
  card is built for "the computer is not sure": the sentence, the closest passage, "read both sides and decide". "Not in
  the source: ..." shows only when there is something to name.
- **"Closest passage", never "proof".** The checker returns a probability and nothing else. The passage is our word match
  (rare shared words, figures count double, the tour's own name and country never count) over the same pieces
  `grounding.unit_source` gave the checker, the "days cannot be split" fallback included. A weak match shows the whole
  source day or field. A fact that stands only in a day that was not compared is named as such.
- **The panel is the whole source**: every field and every line, also the text before day 1. The checker's own day text
  loses line breaks and repeated blocks, so the panel does not use it.
- **Keep lives in `shared.decision_log.outcome`** on the sentence's own rows, like the "not in the source" mark: no table,
  no migration. `truth` is null for a plain Keep, because "correct" is not "the source says it", and these rows calibrate
  the checker. The optional answers are real labels (true / false).
- **A Keep that stores nothing is an error.** No check row: no button, and the card says why. 0 rows updated: 409
  `not_stored`, the card stays.
- **A stored violation gets its sentence's key and day.** It carries neither. It goes to the unit with the same words, the
  ones the checker accepted last, so one sentence is one card with the strongest reason first.
- **The same sentence on another day is another question.** "Breakfast is included" can be right on day 2 and wrong on
  day 5. Only places with the same key (subtitle, summary, highlights) are kept together; the others are offered one by
  one.
- **A kept sentence is never hidden.** It folds to "Kept by X on Y" in every later version. A sentence that opens with "It",
  "They", "There" is asked again when the sentence before it changed: the hash of that sentence is stored with the answer
  (`before`).
- **Elephant riding**: a sentence with riding has no answer here (409 `policy_sentence`), only a link to its own finding. A
  Keep is never read by the publish gate.
- **One sentence is one card, also at "St. Mary".** The checker stops there, so a sentence can be two pieces with a key
  and a verdict each. The card is the whole sentence (`sentence_text.whole`): its place, its passage, its riding test and
  its keys (`check.subject_keys`). The page sends all of them (`also`) and they are stored together or not at all. It is
  kept only when every doubtful piece is; a piece without a check row takes the button away. The text of the whole
  sentence is hashed with the answer (`whole`), so a kept piece is asked again when the rest of its sentence changed.
- **The card is the sentence that is doubted, not a longer one that holds its words.** "Cycle through the rice fields" also
  stands in "Cycle through the rice fields at dawn". `sentence_text.places` takes the place where the words are a sentence
  or a checked piece of their own (a highlight: the whole item); only without one, a place inside other words. The card and
  the answer (`whole_sentences`: riding test, stored hash) read the same places.
- **A title does not end a sentence**: "Gen.", "Prof.", "Capt.", "Ft." and others joined "St." in the one list
  (`copy_repair._ABBREVIATION_RE`). "Ave." and "Rd." can also end a sentence; the two sentences then count as one, which
  the page shows.
- **Another person's answer** is replaced only after a question that names them (409 `other_answer`), in both directions.
- **No reload after an answer.** Only that sentence changes in the loaded review, so typing that is not saved survives,
  also when someone else saved in between. The review is not read again when the connection comes back either
  (`refetchOnReconnect: false`): a new text rebuilds the form.
- **No "save with only Keeps".** It would make a hand-edited copy without an edit, and publishing that locks the Master.
  The page says "All answered. Nothing to edit here" and the approver uses Approve in the list.

### Changed

- New `services/quality/sentence_text.py`, `sentence_source.py`, `sentence_answers.py`; `review_days.findings` returns
  `check` on a source-check finding and `kept`; `GET .../findings` returns `source_fields`.
- `POST .../claims/label` takes `kept`, `basis`, `replace`, `also`; its errors carry a code. Audit actions `review.sentence_kept`,
  `review.sentence_keep_undone`, `review.sentence_marked_unsupported`, `review.sentence_unsupported_undone`.
- `decide.record_outcome` takes `truth=None` and `extra`; an approve keeps both answers. `grounding.record_rejected_outcome`
  and `clear_rejected_outcome` are gone (their one caller is `sentence_answers.answer`).
- Frontend: `SourceCheckCard.tsx`, `SourcePanel.tsx`, `useSourceAnswers.ts`, `sourceCheck.messages.ts`, `lib/sourceCheck.ts`.
  The plain fields use the days' editor with marks, so a finding in the summary is highlighted too. A finding's key no
  longer depends on its position in the list.

### Tradeoffs

- The word match can pick a wrong passage, and fails on a source that is not in English. The whole source is one click away.
- Any change of the source, also of the price, resets the answers on subtitle, summary and highlights: the whole source is
  in their key (`grounding.SOURCE_FIELDS`), as for the checker's own answers.
- The limits of the word match are constants in code (display only). A setting was out of scope.

### Should know

- The AI writer does not read these answers. A new AI run can still cut or reword a kept sentence; the button says so.
- After a hand edit the card disappears because nothing checked the new sentence. The page says "has not been checked".
- SEO title, SEO description, mobile card, description and name are never checked against the source (`GROUNDED_FIELDS`).

## PR 2: Remove this sentence, by code only

### Decisions

- **The preview is planned on the server, on the text in the editor.** `POST .../sentences/plan` gets the edited fields and
  writes nothing. Ticking a place asks again with the ticked ids, so every limit is read with all ticked cuts in place:
  two cuts that are fine alone cannot empty a day together. One rule set, tested in Python, none in the browser.
- **"Put into the text" changes the page only.** Every text box is set while it still holds the text the plan was made on,
  all of them or none. "Save draft" stays the one write, with one audit row.
- **The whole sentence goes.** The checker's piece can stop at "St."; the cut takes the sentence around it, and a paragraph
  of one sentence goes with its blank line (`copy_repair._cut` leaves an extra one, so this module has its own cut).
- **Not cut by code**: fact lines (meals, overnight, distance), elephant riding, names and titles, the only sentence of a
  field (also of the optional ones), a day's only prose, a highlight when 3 would not stay, an SEO text that would be too
  short or incomplete. The button is disabled with the reason, next to "Edit by hand".
- **A second question** for permit, visa, insurance, age, health, safety, "not included", fee and cancellation text. Such a
  sentence is never ticked elsewhere. The word lists are wide on purpose ("at least 12 years old", "under 10", "isn't
  included", "pay locally", "heart conditions"): a needless question costs one click, a missed one loses a condition. A
  number with a unit is no age ("at least 5 km"). "Not provided", "not part of the tour", "extra", "your own", "not
  allowed", "minimum age: 12", "able to swim" are on the lists too. An unusual wording can still be missed, so a copy with
  any "not", "no", "only", "must", "minimum" or the like is never ticked beforehand, on a list or not.
- **Other places**: exact copies are ticked. The same figure with the same noun ("14 stone bridges", "14 bridges") or the
  same year is listed unticked, **also when the source has it** (changed after the review): the usual "not sure" sentence
  has nothing the source lacks, so the list was empty and the page said there was nothing. A name is listed when the
  source lacks it. A name the source has is mostly a town that stands in every day: its places are not listed, the page
  names it and says why. Numbers in words count ("twenty-five", "a hundred and twenty"), and a name that only opens
  sentences does when the page and the source never have it as a common word. The search can still miss a place, so the text
  describes the search and never says that there is none.
- **The fields to read again open inside the preview** (Summary, Highlights, SEO, mobile card), with the ticked cuts in
  them. They were links that closed the preview and dropped every tick.
- **The words are cut where they stand on their own.** A highlight that IS the sentence wins over a longer one with the
  same words, in the browser (`placeNow`) and on the server (`Page.target`). When the line was edited by hand and no line
  is the sentence any more, the page does not go to another line that only holds the words: that is another highlight.
- **A possible half sentence is shown** (`half`). The title list cannot be complete, so a short word with a stop on the
  edge of a cut gets a warning, unless the page or the source has the same word without the stop ("Hue"). A sentence that keeps one mark of a pair of
  quotes or brackets is shown the same way. A list number goes with the only sentence of its line; the list is not
  numbered again.
- **Several removals before one save** are all remembered: the places still to edit stay listed until their words are
  gone, and Undo takes back the newest removal whose text nobody typed in since. A day's title is a place of its own: it is
  read, named and opened as the title. A removal whose texts are all back (the day's own "Undo changes") is forgotten.
- **The keyboard keeps its place**: closing the preview goes back to its button, the last Undo to the text that is back.
- **The next sentence** that opens with "It", "There", "From there" is named in the preview and opened after it.
- **Two people**: a save sends the hash of each field it was edited on (`field_shas`). The API refuses only a field that
  changed (409 `stale_fields`, nothing saved, the other text and name in the answer). The page then puts the edits on the
  new text: different days are saved together and the page says so; the same place is shown side by side, and the edits
  stay in the page until the person chooses. A day is found by its unchanged title and text together,
  wherever it stands now; the text alone does not show which day it is ("Free day." can be any day). A changed day is
  found by its place, only while every day stayed at its place: the same number, and its text or its own title. Equal
  numbers alone prove nothing (one day out and one in leaves 1..N). An edit goes in without a question only on a day whose
  title and text are still the ones it was made on. Otherwise nothing is put together or saved, and the page shows both
  texts. The price: "not certain" also when the other person rewrote a day's text and title together, and when one person
  changed the title and the other the text of the same day.
- **Removing writes no "not in the source" answer.** People also remove for style, and that would spoil the labels.
- **Review fixes (18/12).** A sentence that cannot be cut (only sentence, title, fact line, policy ...) takes nothing else
  with it: the plan ticks nothing unless the page sent `take`, and "Put into the text" stays off. Kept findings carry
  `cut_problem` too (Undo moves one back from the cache). The second question shows when any ticked sentence is
  sensitive. More "not included" / fee wordings (self-paid, pay on board, pay half price, settle ... themselves). The plan
  request is bounded (120k characters of text, 200 list items, 40 fields; 422) and runs in a thread. The stale answer
  names nobody for my own save or a save older than the draft's last change. A save sends `cuts` (the removed sentences)
  for its audit row (`details.cuts`); the removals are forgotten once saved.

### Changed

- New `services/quality/sentence_cut.py`, route module `review_sentences.py`, policy and snapshots for the new route.
- `PUT /tours/{id}/draft` takes `expected`; `tour_draft.field_sha` / `stale_fields`; `GET .../findings` returns `field_shas`
  and `check.cut_problem`.
- Frontend: `SentenceCutDialog.tsx`, `useSentenceCut.ts`, `useDraftSave.tsx`, `sentenceCut.messages.ts`, `lib/sentenceCut.ts`;
  `ChangeBlock.tsx` moved out of `PublishDialog.tsx`.

### Tradeoffs

- The search finds words: "130 years old" is not found from "built in 1893".
- The word lists (what needs a second question, numbers in words) are English and fixed in code.
- A figure the source has can stand in many places ("2 hours"): the list gets longer, nothing in it is ticked.
- `expected` is optional: the draft editor in Master Content does not send it yet and saves as before.

### Should know

- Agencies' adapted copies are not touched. After a publish the normal chain runs (atomize, source fan-out), and the tour
  sync check is owed as after any tour change.
- Both lists of `test_aa882_staff_authz` and the route count of `test_aa1097_admin_pipeline_package` grew by the new route.
