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
