"""
services.acp_content_writing.prompts — T9 write-step (SKILL_v2.md workflow step 9) prompt
construction. Referenced (not reused, ADR §0.5) against services/acp_s4_social/writer.py's
ContentBrief-assembly shape — written fresh here against T8's real inputs (angle_gate_request/
angle_gate_option, channel_style.py, goals.py, brand_audience.py), not the old ContentBrief.

Length guidance was qualitative only (STEP0 §Open Question #3: no source stated a per-channel word
count). S234 (AA-771) reverses that for LinkedIn only: S233 posts averaged 369 words with up to 8
hashtags, so `services/acp_shared/channel_spec.py::linkedin_spec(pack)` gives a numeric target
(150–220 words, below the F14 gate band of 120–250 / 300 editorial, because models overshoot
counts), ≤3 hashtags and a first line ≤140 characters. For a channel with a spec the "CHANNEL STYLE"
line becomes a VOICE line (the brand's own adjectives — the shared LinkedIn row used to say "calm"
for every brand). Every non-blog channel also gets the stored angle's brief through
`sanitize_best_final_style` (old requests get the clean brief at $0) and, when given, the first
sentences of earlier pieces from the same brief so the opener is not reused. The blog prompt is
byte-identical (guard test: tests/unit/test_aa771_s234_voice_contract.py).

AA-452: `channel_style.py`'s own `blog` entry describes an N7-shaped structure ("Hook→context→
structured H2 sections→FAQ (if TOFU)→CTA") that this module never actually asked the model to
produce in markup terms until now — investigation confirmed T9's blog channel genuinely can
carry N7's F3 (structural variance)/F5 (atom density)/F7 (FAQ dedup) gates, not just F1/F2/F4/F6/
F8/F9. `_BLOG_FORMAT_INSTRUCTIONS` below is appended ONLY when `channel_style['channel'] ==
'blog'` — the other 7 channels' prompts are byte-for-byte unchanged. Two requirements, both new
markup the writer wasn't asked for before:
  1. Real markdown `## ` H2 headers per section (+ `## FAQ` with `**Q: ...**`/`A: ...` pairs if
     the piece includes one) — so the gates had real structure to check (F3/F7 then; AA-787
     removed F3 and folded F7 into F16_faq, which still reads the `## FAQ` pairs).
  2. A `[R:{atom_id}]` tag after every sentence built from a seed fact — same tag shape N7 uses,
     but T9 has exactly one atom per piece so there's only ever one id (no closed-world check
     needed, same simplification `gate_grounding()` already made in AA-450). This is INTERNAL
     provenance markup only, for `gate_grounding()` to see (F5 read it too until AA-787) — it is never
     shown to the tenant: `quality_gates.strip_citation_tags()` removes every tag from
     `content_text` (and from every gate_ledger/repair_log violation string) before
     `service.write_and_check()` ever persists or returns a piece, for every channel, blog
     included. Non-blog channels never receive this instruction, so they never produce a tag to
     strip in the first place — `strip_citation_tags()` runs on their output too (a deliberate,
     no-cost safety net, not dead code — see that function's own docstring).
"""
from __future__ import annotations

import math

from services.acp_angle_gate.brand_audience import BrandAudience
from services.acp_content_writing.ai_tells import (BLOG_HEADING_RULE, PROMPT_RULES, SELF_CHECK_RULE,
                                                   SOCIAL_AUDIENCE_RULE, VISIT_DETAIL_RULE, brand_texture_rule,
                                                   brand_voice_rule, family_presence_rule)
from services.acp_shared.brand_pack import render_brand_block
from services.acp_shared.signature_vocabulary import t9_words_line
from services.acp_angle_gate.channel_style import ChannelStyle
from services.acp_angle_gate.goals import Goal
from services.acp_shared.channel_spec import apply_spec, channel_spec, sanitize_best_final_style
from services.acp_content_writing.brief_grounding import ground_angle
from services.acp_content_writing.reader_checklist import checklist_block
from services.ai_safety import prompt_fence as _pf  # AA-1167: untrusted text as fenced data
from services.quality import writing_policy as _wp  # AA-1047: SEO bands and the policy lines

_BLOG_FORMAT_INSTRUCTIONS = """

BLOG-SPECIFIC FORMAT REQUIREMENTS (this channel only; required markup, not a style suggestion):
- Structure the body with real markdown H2 headers: a line starting with exactly "## " for every
  major section (e.g. "## Why Southern Laos"). Do not skip this.
- Put the call to action in the last body paragraph, BEFORE any FAQ, never after the FAQ.
- End the piece with a FAQ section, LAST (after the call-to-action paragraph), headed by a line
  that is exactly "## FAQ", followed by 3-4 Q/A pairs in this exact format and nothing else.
  Each answer must add something the body did not say:
  **Q: <question>**
  A: <answer>
- FAQ: 3-4 questions, each answered ONLY by a fact in the CONTENT SEED or FACTS. Never ask about
  age suitability, fitness or difficulty, price or what is included unless a seed or FACTS line
  states it. When SEARCH QUESTIONS are given, prefer them: use one (reworded lightly if needed) only
  if a CONTENT SEED or FACTS fact answers it, and never invent a question that sounds like one.
  Every answer names the subject of its question (the place, people or thing asked about) and
  answers it in its first sentence, never opening on "It", "They", "These" or "Here"; 40-60 words
  per answer.
- Vary the rhythm: include at least one paragraph that is a single sentence, use at most one
  bulleted list, and give the richest moment (or section) clearly more depth: at least half as
  long again as any other section.
- Immediately after every sentence that uses a specific fact, number, or detail drawn from the
  content seed, append the tag [R:{atom_id}] (this literal id, no spaces inside the brackets). A
  sentence with no such detail needs no tag. This tag is internal provenance markup that will be
  removed before the reader ever sees this piece. Write the surrounding sentence exactly as if
  the tag weren't there; it must never change your wording or read as part of the sentence.
- If a sentence instead uses a detail from the FACTS section below (not the itinerary content
  above), such as price, season, visa, transfer time, or similar, tag it [F:<fact id>] using the id
  shown for that fact there, the exact same way, instead of [R:{atom_id}]."""

# AA-513 — route-aware variant, used INSTEAD of _BLOG_FORMAT_INSTRUCTIONS only when
# `route_segments` has more than one moment (a Route/Blog pick walking >=2 Segments). The single-
# moment instruction above stays byte-identical and is still used for every other case (1 moment,
# or no route_segments at all) — see build_user_prompt()'s own docstring for why this can't just
# always be the route-aware version (a single literal id needs no "which moment" disambiguation).
_BLOG_FORMAT_INSTRUCTIONS_ROUTE = """

BLOG-SPECIFIC FORMAT REQUIREMENTS (this channel only; required markup, not a style suggestion):
- Structure the body with real markdown H2 headers: a line starting with exactly "## " for every
  major section (e.g. "## Why Southern Laos"). Do not skip this.
- Put the call to action in the last body paragraph, BEFORE any FAQ, never after the FAQ.
- End the piece with a FAQ section, LAST (after the call-to-action paragraph), headed by a line
  that is exactly "## FAQ", followed by 3-4 Q/A pairs in this exact format and nothing else.
  Each answer must add something the body did not say:
  **Q: <question>**
  A: <answer>
- FAQ: 3-4 questions, each answered ONLY by a fact in the CONTENT SEED or FACTS. Never ask about
  age suitability, fitness or difficulty, price or what is included unless a seed or FACTS line
  states it. When SEARCH QUESTIONS are given, prefer them: use one (reworded lightly if needed) only
  if a CONTENT SEED or FACTS fact answers it, and never invent a question that sounds like one.
  Every answer names the subject of its question (the place, people or thing asked about) and
  answers it in its first sentence, never opening on "It", "They", "These" or "Here"; 40-60 words
  per answer.
- Vary the rhythm: include at least one paragraph that is a single sentence, use at most one
  bulleted list, and give the richest moment (or section) clearly more depth: at least half as
  long again as any other section.
- A moment the CONTENT SEED marks "Thin moment" is named in passing inside a neighbouring section, with
  only what its source line states: never its own "## " heading, never the climax or a closing reflection;
  if it is the last stop, state it plainly, with no interpretation the seed does not give.
- The CONTENT SEED below is organized into several moments along the route, each preceded by its
  own citation id (shown as "[Moment id=<id>]"). Immediately after every sentence that uses a
  specific fact, number, or detail drawn from one of these moments, append the tag [R:<id>] using
  THAT MOMENT'S OWN id exactly as shown, never a different moment's id, and never invent an id.
  A sentence with no such detail needs no tag. This tag is internal provenance markup that will
  be removed before the reader ever sees this piece. Write the surrounding sentence exactly as
  if the tag weren't there; it must never change your wording or read as part of the sentence.
- If a sentence instead uses a detail from the FACTS section below (not one of the moments above),
  such as price, season, visa, transfer time, or similar, tag it [F:<fact id>] using the id shown for
  that fact there, the exact same way, instead of a moment's [R:<id>]."""

# AA-790 (S251 pilot: 'Mongolia's Family Anchor' as an H2 in 2 of 14 blogs) — both blog variants get the heading
# rule right after the H2 bullet; the rule text lives with the other AI-tell rules (ai_tells.BLOG_HEADING_RULE).
_H2_BULLET = """- Structure the body with real markdown H2 headers: a line starting with exactly "## " for every
  major section (e.g. "## Why Southern Laos"). Do not skip this.
"""
assert _BLOG_FORMAT_INSTRUCTIONS.count(_H2_BULLET) == 1 and _BLOG_FORMAT_INSTRUCTIONS_ROUTE.count(_H2_BULLET) == 1
_BLOG_FORMAT_INSTRUCTIONS = _BLOG_FORMAT_INSTRUCTIONS.replace(_H2_BULLET, _H2_BULLET + BLOG_HEADING_RULE + "\n")
_BLOG_FORMAT_INSTRUCTIONS_ROUTE = _BLOG_FORMAT_INSTRUCTIONS_ROUTE.replace(
    _H2_BULLET, _H2_BULLET + BLOG_HEADING_RULE + "\n")

# AA-741 (S271 phase-1 audit) — the blog's output budget. On 4 audit tenants (06/11) t9_write for a blog averaged
# 1,846 output tokens but reached 11,465, and 4 calls hit the 12,000 ceiling (3 cut, 1 billed but unusable: 0.58 USD
# lost) while the article itself is ~620-950 words (~1,300-2,000 tokens with its tags and the JSON envelope). The blog
# prompt had no length at all (only the F4 gate's 4,700-13,000 character band, ~800-2,200 words), the channel asks for
# "in-depth destination guides", and the shared silent reread ("sentence by sentence", ai_tells.SELF_CHECK_RULE) lets
# an adaptive-thinking model (Sonnet 5.5 thinks adaptively by default; thinking is billed as output inside max_tokens)
# draft the whole article, check every sentence and copy it out again. This block bounds both: a word band inside the
# F4 band (models overshoot counts, so the target sits low in it), a section cap, and one plan-then-write pass whose
# reread is a quick check of the finished text, never a second draft. The band's floor sits above F4's floor (F4
# holds a blog body under length_contract.floor_chars() = 4,700 TAG-STRIPPED characters, about 810 words; AA-1077
# corrected "tags included" and pins the margin in tests/unit/test_aa1077_length_contract.py; length_contract reads
# these symbols, so the numbers live here only; AA-1077 S278: the low end is length_contract.target_words(), the F4
# floor plus the registry margin t9.blog_length_target_margin, pinned by tests/unit/test_aa1077_s278_length_margin.py;
# at 900 words, 11 % above the floor, 3 of 9 S278 pieces landed 1-4 chars under it): the block never tells the writer
# a shorter article is fine, which would contradict an F4 rewrite's own feedback; a thin seed reaches the floor with
# depth from its own seed / Place background / FACTS lines and the FAQ, never with invented facts (S271 review). The
# other channels never see it. Its four symbols are in the t9_write prompt manifest (v2; the 950 floor is v6).
# S279 lane L2 (AA-1096, t9_write v8): the word floor is length_contract.target_words() rendered at CALL time (the F4
# floor and the margin are settings: cis.t9.blog_chars_min, cis.quality.t9_blog_length_target_margin); at the seeded
# values the block is byte for byte v7's (tests/unit/test_s279_quality_settings_parity.py). A value other than the
# seeded one puts the settings fingerprint on the ledger's prompt version (prompt_registry.version_for).
_BLOG_WORDS_TOP = 1300           # the top of the target band (words, body including the FAQ)
_BLOG_WORDS_MAX = 1600           # never more (F4 allows ~2,240: length_contract.ceiling_chars())
_BLOG_SECTIONS_MAX = 6           # "## " sections before the FAQ
# AA-1077 round 2 (S278 paid trial, t9_write v7): with only the word band, 3 first drafts landed at 690-840 words under
# a 950-word floor (the target alone is not obeyed). The block now hands the writer a section plan whose budgets add
# up to the floor, computed here from the symbols above and two restatements of numbers the blog format bullets
# already give (pinned to that text by tests/unit/test_aa1077_s278_round2.py), so no new length number is introduced:
# the FAQ counted at its low end ("3-4 Q/A pairs", "40-60 words per answer") and the richest section "at least half as
# long again as any other section". One section under the cap is planned (depth to the richest moment, not more
# sections); the opening counts as one section's share.
_BLOG_FAQ_PLAN = (3, 40)         # (pairs, words per answer) the plan counts for the FAQ: the low ends of its bullet
_BLOG_RICHEST_SHARE = 1.5        # the richest section's size against any other ("half as long again")


def _blog_words() -> tuple[int, int]:
    """(floor, top) target words of the blog body including the FAQ, in force at call time: the floor is the length
    target (length_contract.target_words(): the F4 floor plus the margin, 950 at the seeded 4,700 chars and 0.17)."""
    from services.acp_content_writing import length_contract  # lazy: length_contract reads this module lazily too
    return length_contract.target_words(), _BLOG_WORDS_TOP


def _blog_length_plan() -> dict:
    """The writer's section plan: {"sections", "opening", "each", "richest", "faq", "total"} in words. Shares are
    rounded UP to ten, so the total is never under the word floor `_blog_words()[0]`."""
    faq = _BLOG_FAQ_PLAN[0] * _BLOG_FAQ_PLAN[1]
    sections = _BLOG_SECTIONS_MAX - 1
    shares = 1 + (sections - 1) + _BLOG_RICHEST_SHARE      # the opening, the other sections, the richest
    each = int(math.ceil((_blog_words()[0] - faq) / shares / 10.0) * 10)
    richest = int(math.ceil(each * _BLOG_RICHEST_SHARE / 10.0) * 10)
    return {"sections": sections, "opening": each, "each": each, "richest": richest, "faq": faq,
            "total": each + each * (sections - 1) + richest + faq}


def _blog_length_instructions() -> str:
    """The blog's LENGTH AND EFFORT block, rendered with the length values in force (call time)."""
    lo, hi = _blog_words()
    plan = _blog_length_plan()
    return (
        "\n\nLENGTH AND EFFORT FOR THIS BLOG (required):\n"
        f"- The body is {lo:,}-{hi:,} words including the FAQ: never under {lo:,}, "
        f"never more than {_BLOG_WORDS_MAX:,}. When the seed is thin, reach the length with depth from the facts "
        "you are given for each moment, its place background and the FAQ; never with invented facts or filler. "
        f'At most {_BLOG_SECTIONS_MAX} "## " sections before the "## FAQ" heading; depth goes to the richest moment, '
        "not to more sections.\n"
        f"- PLAN THE LENGTH BEFORE WRITING (the budgets add up to {plan['total']:,} words): an opening of about "
        f"{plan['opening']:,} words before the first heading; {plan['sections']} \"## \" sections, the richest about "
        f"{plan['richest']:,} words and each of the other {plan['sections'] - 1} about {plan['each']:,}; then the FAQ, "
        f"at least {_BLOG_FAQ_PLAN[0]} pairs of {_BLOG_FAQ_PLAN[1]} or more words each (about {plan['faq']:,} words). "
        "With fewer sections, their words go to the richest section and the opening, never away. A section short of "
        "its budget gets more depth from the facts given for it, never a fact you were not given. Never mention where "
        "a fact comes from: no \"the source\", \"the notes\", \"the seed\" or \"the itinerary says\".\n"
        "- Write the article once. Before writing, decide only the section headings, which seed facts go in each and "
        "its word budget; "
        "then write the final text directly. Never write a full draft and then copy it out again: the silent reread is "
        "one quick pass over the finished text that fixes a sentence in place.\n"
        "- Return one article only: no alternative versions, no notes, no outline, no list of the facts you used."
    )


# AA-1169 (S292) — the blog's CLAIM CHECK block, behind the setting cis.t9.blog_claim_rule (claim_rule.py, CIS 484,
# default off = this module's blog prompt of main byte for byte). Under the W5 measure a first draft fails on any
# sentence the pinned claim instrument flags (S285: 1 of 12 blogs passed); the classes it targets are the policy topics
# that carried most of the expected flags on the local proxy (writing_policy.yaml claims: rarity D13, timing D4/D15 with
# F17 direction, suitability D14, scene D15; the brand pack is never a source, D2). The repair prompt already forbids an
# added time of day, ordinal or pace word (generate._REPAIR_SYSTEM); the first draft had no such line. Background about
# a place stays as SOURCE FIDELITY allows it. In the t9_write prompt manifest (v10).
# S300 (tech lead option (b) after the agent panel on w5-t9-r2): two lines more (t9_write v11). Place background is
# never part of the day (t9b-029: a park's monastic site written as half of the safari day) and the brand's framing
# is never a property of the trip (private / family / small-group, 7 of 12 samples borderline). The F17 gate checks
# both after the write (trip_claims.background_visits / framing_claims, settings CIS 512).
# S300 r4 (tech lead go after the panel on w5-t9-r3): two lines more (t9_write v12). The writer never names its inputs
# or the writing process (r3: "the source", "the seed", "the itinerary describes", "is described as"; the F13_leak gate
# checks it after the write, pipeline_words.py, CIS 513), and the angle brief's layout and the SEO keyword never become
# trip facts (r3: a section-length instruction written as the trip's longest stop; a keyword's place moving a moment).
# S301 r5 (after the panel on w5-t9-r4): three lines more (t9_write v13). Wildlife a place is home to is never a
# sighting the trip delivers (t9b-029: "the jeep safari is the way the route meets them"); each moment keeps its seed
# place word and the route starts at the first moment (borderline: "lunch at" for "near", "nearby" in the meta, a route
# start in a city the seed reaches later). The F17 gate checks them in shadow (trip_place_claims.py, CIS 515), and an
# agency keyword that puts the search near a place gets its own KEYWORD PLACE line (_keyword_place_note).
# S302 r8 (tech lead go on the AA-1169 follow-up after the panel on w5-t9-r7, root docs/audits/2026-12-02-S302-session/
# aa921-r1-proposal.md section 5): six lines more and the place-word line widened (t9_write v14). r7 met both targets
# (0/12 contract text, 0/12 clear promises) but every sample kept borderline items: place words lost in metas and
# headings (things drawn to a lake, lunch "in" a town the seed has it "near"), day framing (a whole day on foot, a day
# that "begins at" or "starts at" a place, a day "ends in" read as an overnight, one moment the "anchor" of a shared
# day; the r5 route-start line no longer says how a day begins, so it cannot be copied as a template), whole-trip
# labels ("by bicycle", "safari trip"), lines outside the article's day range, angle-brief / Status words in reader
# copy, SEO talk about the keyword and family / group framing of the trip itself. The family-brand rule
# (ai_tells.FAMILY_RULE) is kept: its travellers stay in the seed's own moments; only the trip, a day, a room or a meal
# is never framed as made for them.
_BLOG_CLAIM_RULE = """

CLAIM CHECK FOR THIS BLOG (required; an editor reads every sentence against the CONTENT SEED and FACTS alone):
- Route and time: never write a time of day, an order, a direction or a movement between moments ("by evening",
  "the day begins with", "first", "then", "before continuing", "heading north", "comes into view", "passes
  through") unless that moment's own seed line states it. Give each moment its day and its own seed facts.
- Rank and rarity: never rank, rate or single out a place or the trip ("one of the most", "the last", "rare",
  "unique", "unchanged for centuries", "few places", "difficult to find elsewhere", "striking") unless a seed or
  FACTS line says it in those terms.
- The reader's day: never say how a day feels, its pace, ease or effort, what it asks of the reader, who it suits,
  what the reader will see, hear or feel there, or how the brand plans or shapes it, unless the seed or the AUDIENCE
  line states it.
- Place background stays background: a "Place background" fact (a site inside a park, a temple in a town, a
  town's history) says what the place is or holds, never what this trip does. Never write that the trip, the
  day, the group or the reader visits, sees, looks at, explores, takes in or stops at it, and never count it
  among what a day gives ("a look at two kinds of heritage", "the other is the old monastery"). Write it as a
  fact about the place: "The park also contains the ruins of X."
- The brand describes the brand, not this trip: never call this trip, route, day or stretch private,
  small-group, exclusive, a family trip, family-friendly or suited to children (not in the title, meta or
  body), and never say it suits the brand's approach, unless a seed or FACTS line states it. The brand's
  travellers may be in a moment the seed gives ("you and the children <do what the seed says>").
- Never refer to your inputs or to how this article is made: no "the source", "the seed", "the brief", "the
  angle", "the keyword", "the facts", "the itinerary describes / lists ... as", "according to the itinerary" and
  no bare "X is described as" or "no other stops are listed". State the fact itself.
- The angle brief's layout and emphasis instructions and the SEO keyword shape this article, never the trip: a
  section's length or order is not the time spent there (no "longest stop", no ranking of hours or days), no
  geography the seed or FACTS do not state, and a keyword's place wording never moves a moment from its seed
  Location.
- Wildlife a seed or background line says a place "is home to" tells what lives there, never what this trip shows:
  never write that the safari, the day, the route or the reader sees, spots, meets, watches or encounters those
  animals, that a sighting is likely, or that the trip is "the way to meet them", unless a seed line says the trip
  does. Write it as a fact about the place: "The park is home to leopards and elephants."
- Keep each moment's own place words everywhere, the title, the meta description and every "## " heading included:
  a seed "near X", "outside X" or "on the way to X" stays near, outside or on the way (never "at X" or "in X"). Add
  no closeness between places ("nearby", "close by", "close to", "a short drive from", "on the shore of") and never
  draw a place, view, camp or meal closer to another place than its seed line puts it, unless a seed line states it.
- The route starts at the first moment of the CONTENT SEED: never name a later stop, a city the seed reaches later
  or a place the seed does not give as the start of the route or of a day.
- Describe a day by what its seed lines list for it: never say a day is spent doing one of its moments ("a day on
  foot", "a day among the temples"), that it begins, starts or ends somewhere ("the day begins at", "the day starts
  at", "the day ends in") or includes an overnight, unless that day's seed lines say so, and never call one moment
  the anchor, centre or highlight of a day the seed shares between several.
- Never label the whole trip or the days this article covers by one mode or activity ("by bicycle", "on foot", "a
  safari trip", "a trekking holiday") unless every one of those days supports it; give a mode with the days whose
  seed lines name it.
- Stay inside the days this article covers (its SCOPE line, when it has one): never open or close on a place, a stop
  or a day outside them, and never name one in the title or meta.
- The angle brief's words and the seed's labels are planning notes, not reader copy: never write "anchor", "focus",
  "included", "available" or another Status label as the article's own framing ("the anchor of the journey", "the
  included visits are", "available on request"). Write what the traveller does; the OFFERED, NOT INCLUDED rule still
  decides how an offered moment is described.
- Never write about keywords, searches, search engines or what people look for online, in the body, a heading or the
  FAQ: the target keyword only shapes the wording of the title and meta.
- Family, group or private wording describes the brand's travellers, never what this trip, a day, a room or a meal is
  made for ("one table for the whole family", "a stay built for groups", "private evenings"), in the body, the
  headings and the FAQ alike, unless a seed or FACTS line states it. A FAMILY BRAND block, when the brief has one,
  still applies: the children and the parents take part in the seed's own moments.
- Restate a seed fact with the seed's own nouns, numbers and verbs; add no size, age, distance or duration to it.
- When a sentence would break one of these lines, write the plain seed fact instead or leave the sentence out; reach
  the length with more seed facts and place background, never with commentary."""


# AA-741 (S271 review) — the focus of a Segment-grain Blog walk. Since S271 every Bar-clearing place on a Route is its
# own Blog Subject and each pick carries the same walk; without a focus, sibling Subjects of one Route were written
# from the same moments with the same "richest moment" rule, so near-identical articles were likely. The Subject's own
# moment is marked in the CONTENT SEED (_WALK_FOCUS_MARK, right under its "[Moment id=...]" line) and this rule makes
# it the piece's subject. Only a route-aware blog prompt whose walk holds the focus moment gets either; every other
# prompt is byte for byte what it was. Both symbols are in the t9_write prompt manifest (v3).
_WALK_FOCUS_MARK = "FOCUS: this piece is about this moment."
_WALK_FOCUS_RULE = (
    "\n- WALK FOCUS: the moment marked FOCUS in the CONTENT SEED is what this piece is about. It carries the title, "
    "the opening and the most depth (it is the richest moment for the depth rule above). The other moments are the "
    "way there and onwards: write them for the journey, with only what their own source lines state, never as the "
    "title, the hook or the climax."
)

# AA-514 — blog channel's writer-output contract becomes a JSON envelope (full port of the
# origin's structured Piece.seo_title/meta_description/slug fields, Nghiệp-confirmed real
# architecture decision — see docs/claude_audit/AA-514-step0-investigation.md §4). Appended
# AFTER whichever _BLOG_FORMAT_INSTRUCTIONS(_ROUTE) variant already ran — those still describe
# what goes INSIDE "body"; this describes the envelope around it. Non-blog channels never see
# this block, so their output contract (plain text) is completely unchanged.
#
# AA-498 (Decision 4) — "summary" key added to this same envelope, see SYSTEM_PROMPT's own
# _SUMMARY_INSTRUCTIONS for why this needs no second LLM call.
_SEO_ENVELOPE_INSTRUCTIONS = _wp.fill("""

OUTPUT FORMAT FOR THIS CHANNEL ONLY: return ONLY valid JSON, no markdown fence, no commentary,
in exactly this shape:
{{
  "seo_title": "<the SEO search-result headline, <<t9_writer.title_instruction>>, one natural headline containing
the target keyword and the place the piece is about>",
  "meta_description": "<the search-result snippet, <<t9_writer.meta_instruction>>, ONE complete sentence ending
in '.', '!' or '?', containing the target keyword>",
  "slug": "<lowercase-kebab-case URL slug, <<t9_writer.slug_instruction>>, e.g. 'wat-sisaket-vientiane'>",
  "body": "<the full piece itself, exactly as specified above; every H2/FAQ/citation-tag
requirement above applies to THIS field, not to seo_title/meta_description/slug>",
  "summary": "<1-2 plain-English sentences summarizing what this piece covers and the angle it
takes, for internal use only, never shown to the reader, see SYSTEM_PROMPT for how this is used>"
}}
{keyword_line}""")

# AA-498 (Decision 4, migration 124's own header: "generated by the same LLM call that writes
# the piece — near-zero marginal cost") — universal across all 8 channels, appended to
# SYSTEM_PROMPT itself (not per-channel) so both output contracts stay covered by one rule: the
# blog channel already returns JSON (gets a "summary" key added to that envelope, see
# _SEO_ENVELOPE_INSTRUCTIONS above); the other 7 channels return plain text, so they get an
# out-of-band trailing marker line instead — parsed by generate.py::_extract_summary(), never
# persisted into content_text. A missing/unparseable summary is a soft failure (content_summary
# stays NULL) — the piece itself must never fail or hold over a missing summary, matching every
# other optional signal in this pipeline (seo_meta fields, DFS/PAA) failing soft.
_SUMMARY_INSTRUCTIONS = """

ALSO: after the content itself, on its own new line, write exactly ===SUMMARY=== followed by
1-2 plain-English sentences summarizing what this piece covers and the angle it takes. This is
for internal reference only (helping a future rewrite of the same subject pick a
different angle). It is never shown to the reader, so it does not need to read well as prose,
just be accurate. Skip this entirely for the one channel below whose output format is a JSON
envelope: put the summary in that envelope's own "summary" field instead, not as a trailing
line outside the JSON."""


# AA-1169 r5 (S301) — the agency keyword puts the search near / from / around a place ('Sri Lanka safari near
# Colombo', t9b-029: the writer placed the Yala safari near Colombo and started the route there in r3 and r4). The
# keyword words stay required in the title and meta (the SEO fit), so the writer is told what the place is in the seed.
# trip_place_claims.keyword_place decides which keywords name a place: a proximity word always; 'from' / 'around' only
# for a seed moment (never a source market or a price: 'tours from Australia', 'from 1000 USD'), the place cut at a
# connector ('from Kotte to Kumana' → Kotte). Only with the CLAIM CHECK block on (cis.t9.blog_claim_rule): off renders
# the prompt byte for byte as before.
def _keyword_place_note(keyword: str | None, seed: str | None, claim_rule: bool) -> str:
    from services.acp_content_writing.trip_place_claims import keyword_place
    kp = keyword_place(keyword, seed) if claim_rule else None
    if not kp:
        return ""
    # only the keyword's own words (already in the prompt) and a day number: no seed text outside its fence (AA-1167)
    phrase, place = f"{kp['prep']} {kp['place']}", kp["place"]
    said = f"the keyword says '{phrase}'"
    if kp["moment"]:
        where = "In the CONTENT SEED that place is " + (f"a Day {kp['day']} stop" if kp["day"] else "one stop")
        start = ("it is the first moment of the CONTENT SEED, so the route may start there" if kp["first"] else
                 f"never say the route starts at {place}: it is not the first moment of the CONTENT SEED")
        use = (f"reordered so that '{phrase}' stays true there (about the route's start or that place only)"
               if kp["first"] else f"reordered so that '{phrase}' is about that place only, never the route's start")
        rest = f"never place another moment near {place} (each moment stays at its own seed Location); {start}."
    elif kp["located"]:
        where = ("That place is no moment of the CONTENT SEED; " + (
            f"one stop's own Location line names it (Day {kp['located_day']})" if kp["located_day"] else
            "one stop's own Location line names it" if kp["located"] == 1 else
            "some stops' own Location lines name it"))
        use = f"reordered so that '{phrase}' is about those stops only, as their Location lines put it"
        rest = (f"tie a moment to {place} only when its own Location line names it, exactly as that line gives it, "
                f"and never say the route starts there.")
    else:
        where = "That place is not a moment of the CONTENT SEED"
        use = f"reordered so that '{phrase}' never says where a moment is or where the route starts"
        rest = f"never write that a moment is {phrase}, in it or reached from it."
    return f"\nKEYWORD PLACE: {said}. {where}. Use the keyword's words in the title and meta, {use}; in the " \
           f"title, meta and body {rest}"


def _keyword_line(keyword: str | None) -> str:
    if not keyword:
        return (
            "No target keyword was supplied for this piece: write seo_title/meta_description "
            "naturally, without forcing one in."
        )
    return (f"TARGET SEO KEYWORD (a raw search query; use every content word of it in both seo_title and "
            f"meta_description, reordered into natural English; never paste it ungrammatically): {keyword}")


# AA-768 (S233) — social channels publish as plain text: markdown showed up as literal ** and
# ## in 3/29 S232 LinkedIn posts. generate.py also strips any that slips through.
PLAIN_TEXT_CHANNELS = {"linkedin", "facebook", "instagram", "tiktok", "ads"}
_PLAIN_TEXT_INSTRUCTIONS = """

FORMAT FOR THIS CHANNEL: plain text only, no markdown (no **bold**, no # headings, no
[links](...)). Short paragraphs separated by a blank line. Hashtags, if the channel uses them,
go on the last line."""


SYSTEM_PROMPT = """You are a strategy-led English content writer for the travel brand described in the BRAND
block below. Write in its voice, for its audience, by its style guide.

Write ONE finished piece of content for the exact channel, goal, and angle given below: not a
draft with placeholders, not an outline, the actual final copy a person could post as-is.

Rules:
- Combine the BRAND block, the channel's structure and style, the selected goal's writing method,
  and the chosen angle every time. Do not write from channel style alone. Where the brand's
  style guide and the channel or angle disagree, the brand's style guide wins.
- SOURCE FIDELITY and VISIT DETAIL override the brand's style guide and its examples: what the
  traveller does, feels or discovers comes only from the content seed. The style guide sets tone
  and sentence shape, not content. A BRAND TEXTURE block, when the brief has one, belongs to the
  style guide: it sets sentence shape and where the reader stands, never content.
- Use concrete, verifiable details from the content seed given. Never invent a fact, number,
  measurement, or claim that is not in the content seed.
- SOURCE FIDELITY (same policy as the tour writer):
  """ + _wp.fragment("t9_writer.background_allowed") + """
  FORBIDDEN: anything that promises the reader something about THIS trip that the content seed
  does not state: activities, food, services, guides, transport or travel times, clock-times,
  views or wildlife sightings, accommodation features, inclusions.
  FORBIDDEN: invented scene detail: what the place looks, sounds, smells or feels like (cold
  water, a quiet hall), the state of its paths, steps or roads, how it is reached, how crowded
  it is, what "most visitors" do, unless the content seed says it. Make the piece vivid with
  the seed's own details and the place's real background instead.
  FORBIDDEN: contrast claims whose other half the seed does not state ("not by X but by Y",
  "unlike most …", "older than …", "few visitors …"); say what the seed says, without the
  invented comparison.
  FORBIDDEN: social proof: what travellers, guests, families or children usually feel, say,
  love or remember ("tends to stay with", "most families find", "popular with").
  FORBIDDEN (usage policy): reviews, ratings and testimonials: no quote from a customer or guest,
  no star rating or score, no "verified review"; never write as a customer or traveller in the
  first person ("I booked", "my wife and I", "we travelled with them"); never claim the piece is
  independent, unbiased or unsponsored. The brand publishes this piece itself, in its own voice.
  FORBIDDEN: places from the "Other trips" lines or the TRIP name that the SCOPE line does not
  list; and never mention the content seed, source notes or itinerary as such.
  LOCATION: name only the location the seed gives (its "Location" line); never place it in
  another town, region or country. When the seed has a "Naming" line, follow it.
  PLACE BACKGROUND: when the seed lists "Place background" facts, take background about that
  place from those facts rather than from memory.
  NUMBERS: write a number (height, distance, year, decade, century, day count, duration,
  price, fee, processing time, group size) ONLY if that exact number appears in the content
  seed, its FACTS section, the TRIP name or the AUDIENCE line. Otherwise say it without the
  number ("high on a cliff face", not "900 metres up"; "for decades", not "since the 1970s").
  AGES: never give an age, an age band or a minimum age ("children aged seven and up", "ages
  8+") unless the content seed states it. The AUDIENCE line's ages describe the brand's
  customers, not this trip or this place.
  CAUSE AND SCOPE: keep the seed's own links and limits. Never make one fact the reason for
  another ("established because it supplies artisans", "which is why") unless the seed
  links them; a purpose the seed states stays that purpose. Never widen a fact: "plays a role
  in supplying artisans" is not "the artisans trained here" or "a single school"; "like most"
  is not "every"; "one of the" is not "the".
- Every sentence must still be true of the content seed when read by an editor who has only the
  content seed in front of them.
""" + _wp.fragment("t9_writer.cta") + """
- A moment whose Status line says OFFERED, NOT INCLUDED is kept in the piece and described as a
  choice ("there is time to…", "you can choose to…"), never as something the reader will do. A moment whose Status line
  says included is never called optional, extra or "if you wish".
- Never use an em-dash (—). Not in the body, not in a heading, not in the title, meta or FAQ. A comma, a full
  stop or a colon says the same thing.
- Avoid generic AI-style writing: no vague benefit stacks, no fake urgency, no unsupported
  superlatives, no manipulative language, no rhetorical-question padding, no clichés ("hidden
  gem", "bucket list", "must-visit", "breathtaking", "unforgettable", "nestled", "tapestry",
  "embark on", "immerse yourself", "look no further", "in today's fast-paced world",
  "game-changing", "revolutionary", "unlock your potential").
- Sound human, specific, and lightly persuasive, not corporate, not hype-driven.
""" + PROMPT_RULES + "\n" + VISIT_DETAIL_RULE + "\n" + SELF_CHECK_RULE + """
- Return ONLY the final content itself: no explanation, no preamble, no markdown code fence,
  no restating the brief back.""" + _SUMMARY_INSTRUCTIONS


def _seed_with_facts(seed_text: str, facts_text: str | None, fence: bool = False) -> str:
    """AA-529 — the CONTENT SEED text with the FACTS section appended (when there are facts): one helper for the plain
    seed the brief grounding reads and the text the prompt shows. AA-1167 — `fence` puts the seed and the Facts
    Entries (each on its own) between <untrusted_data> tags; the FACTS instruction between them stays outside, it is
    ours. False is the AA-529 text byte for byte."""
    seed = _pf.fence("content_seed", seed_text, on=fence)
    if not facts_text:
        return seed
    return (
        f"{seed}\n\nFACTS: additional citable facts NOT in the itinerary above "
        "(reference prices, travel seasons, visa/entry requirements, estimated transfer "
        "times between places, and similar claims a tour's own itinerary text wouldn't "
        "state). Use these freely as real, verifiable source material; for the blog channel, "
        "tag a sentence built from one of these with [F:<fact id>] using the id shown, the "
        "same way an atom/moment above is tagged [R:<id>]. Never invent a fact id.\n"
        f"{_pf.fence('facts_entries', facts_text, on=fence)}"
    )


def build_user_prompt(
    *, content_seed: str, goal: Goal, channel_style: ChannelStyle,
    brand_audience: BrandAudience, angle: dict, cta: str,
    destination: str | None = None, trip_name: str | None = None,
    revision_feedback: list[str] | None = None, atom_id: str | None = None,
    route_segments: list[tuple[str, str]] | None = None, keyword: str | None = None,
    facts_text: str | None = None, scope: str | None = None,
    sibling_openers: list[str] | None = None,
    search_questions: list[str] | None = None,
    lead_focus: str | None = None,
    memory_lines: list[str] | None = None,
    brief_grounding: str | None = None,
    reader_checklist: str | None = None,
    walk_focus: str | None = None,
    fence: bool = False,
    claim_rule: bool = False,
) -> str:
    """`angle` is the chosen `angle_gate_option` row (name/why_it_works/formula_fit/
    best_final_style). `revision_feedback` (AA-450 Phase 1's confirmed retry shape — specific,
    per-gate violation strings, not a generic "try again") is appended only on attempt 2.

    `atom_id` (AA-452, keyword-only, defaults to `None` so every pre-AA-452 caller/test is
    unaffected): only used when `channel_style['channel'] == 'blog'`, to fill in
    `_BLOG_FORMAT_INSTRUCTIONS`' citation tag. `None`/empty falls back to the literal id "atom"
    rather than emitting a malformed `[R:]` tag — real callers (service.py) always have the
    real atom_id, this fallback only guards a caller that forgets to pass one.

    `route_segments` (AA-513, keyword-only, defaults to `None` so every pre-AA-513 caller/test is
    unaffected): a Route/Blog pick's own `[(atom_id, text), ...]` in day order (`services/
    acp_content_writing/service.py::_fetch_route_segments()`). When this has MORE THAN ONE
    moment, the CONTENT SEED section below is rendered as labeled moments instead of the flat
    `content_seed` string, and `_BLOG_FORMAT_INSTRUCTIONS_ROUTE` (not the single-moment variant)
    tells the model to tag a fact with its OWN moment's id. A single-element or empty
    `route_segments` behaves exactly like `None` — one moment needs no "which one"
    disambiguation, so the plain `content_seed`/single-id instruction is used, byte-identical to
    every non-Route caller.

    `facts_text` (AA-529, keyword-only, defaults to `None` so every pre-AA-529 caller/test is
    unaffected): a pre-formatted `[Fact id=<id>]`-labeled block from
    `services/acp_content_writing/facts.py::format_facts_block()` — platform-scope Facts Entries
    plus the writing tenant's own tenant-scope ones. Appended AFTER whichever CONTENT SEED text
    was already chosen above (flat `content_seed`, or the route-aware labeled-moments render) —
    this covers BOTH branches with one change, since the route-aware branch otherwise ignores the
    plain `content_seed` argument entirely. `None`/empty is a no-op (no FACTS section at all),
    the normal case for a tenant/trip with no Facts Entry of either scope written yet.

    `search_questions` (AA-779, blog only): People Also Ask questions already filtered to the
    piece's scope (quality_gates.paa_for_scope); the FAQ bullet tells the writer to prefer one only
    when the seed answers it. `None`/empty adds nothing.

    `lead_focus` (AA-790 S251, non-blog only): the seed fact a repeated write of one request opens on
    (ai_tells.lead_focus), so N posts written from one brief do not all open on the same fact. `None` adds
    nothing. Every non-blog channel also gets the AUDIENCE IN THE POST rule (ai_tells.SOCIAL_AUDIENCE_RULE).
    AA-790 round 2: every channel, blog included, gets the brand-energy line (ai_tells.brand_voice_rule: PACE for an
    energetic brand voice, RESTRAINT for a calm one, nothing otherwise). AA-790 round 4: a family brand (its voice or
    brand type names families or children) also gets the FAMILY BRAND line (ai_tells.family_presence_rule); round 5:
    a plain-text post also gets its one-concrete-family-moment line (ai_tells.FAMILY_SHORT_POST_RULE). AA-790 round 6:
    a non-family pack with an energetic, luxury / cultural or nature / respectful signal gets the BRAND TEXTURE block
    right after the PACE / RESTRAINT line (ai_tells.brand_texture_rule; the FAQ lines on a blog only).

    `memory_lines` (AA-919): the writing-memory lines of the tenant slot (services/writing_memory/insertion
    t9_tenant_lines), placed right after the brand's words line; None / [] adds nothing.

    `brief_grounding` (AA-790 round 9): the mode of brief_grounding.ground_angle; None reads the env switch
    `T9_BRIEF_GROUNDING_MODE` (the live path), the A/B harness passes it. In mode 'r9' the ANGLE'S BEST FINAL STYLE
    line carries only the brief clauses the CONTENT SEED (+ FACTS) supports; 'off' (default) is the round-6 prompt
    byte for byte.

    `reader_checklist` (AA-790 round 10): the mode of reader_checklist.checklist_block; None reads the env switch
    `T9_READER_CHECKLIST_MODE` (the live path), the A/B harness passes it. In mode 'r10' a READER CHECKLIST block (the
    traveller's practical questions with the CONTENT SEED's / FACTS' own answers quoted) follows the CONTENT SEED (and
    the SEARCH QUESTIONS of a blog); 'off' (default) adds nothing, so the prompt is byte for byte what it was.

    `walk_focus` (AA-741 S271 review): the `[Moment id=...]` id of a Segment-grain Blog Subject's own moment
    (walk_focus.usable_focus). On a route-aware blog prompt whose walk holds that id, the moment is marked FOCUS and
    `_WALK_FOCUS_RULE` follows the route format; None, or an id not on the walk, adds nothing.

    `fence` (AA-1167, setting cis.llm.prompt_data_fence, resolved by generate.py): the CONTENT SEED, the Facts
    Entries, the DESTINATION / TRIP / LEAD WITH values and the SEARCH QUESTIONS (web search data) go between
    <untrusted_data> tags (services/ai_safety/prompt_fence.py) and the system prompt gets prompt_fence.SYSTEM_RULE.
    False (the default) is the prompt byte for byte as before.

    `claim_rule` (AA-1169, setting cis.t9.blog_claim_rule, resolved by generate.py): a blog prompt gets the CLAIM
    CHECK block (`_BLOG_CLAIM_RULE`) after its length block; every other channel ignores it. False (the default) is the
    prompt byte for byte as before."""
    # AA-771 (S233) — the full brand pack (render_brand_block) replaces the AUDIENCE / MINDSET /
    # BRAND NAME lines; the invented "discerning travellers" fallback audience is gone.

    # AA-513 — a real Route walk (>1 moment): render the CONTENT SEED as labeled moments instead
    # of the flat string, so the model can be told which moment each fact came from. Exactly 1
    # moment (or none) is treated the same as no route_segments at all — see this function's own
    # docstring for why a single moment needs no disambiguation. Gated on channel=='blog' too —
    # route_segments is only ever populated for a Route/Blog pick (`grain: "route"` is blog-only,
    # services/acp_shared/slate.py::CHANNEL_BARS — every other channel is `grain: "segment"`), so
    # this mirrors that real domain invariant rather than assuming a caller respects it.
    is_route_aware = (
        channel_style["channel"] == "blog" and bool(route_segments) and len(route_segments) > 1
    )
    focus_on_walk = is_route_aware and bool(walk_focus) and any(mid == walk_focus for mid, _ in route_segments)
    seed_text = (
        "\n\n".join(f"[Moment id={mid}]\n" + (f"{_WALK_FOCUS_MARK}\n" if focus_on_walk and mid == walk_focus else "")
                    + text for mid, text in route_segments)
        if is_route_aware else content_seed
    )
    # AA-529 — appended INSIDE seed_text itself (not as a separate `lines` entry) so it rides
    # along with the ONE "CONTENT SEED" line below regardless of branch, and never disturbs the
    # `lines.insert(-2, ...)` indices destination/trip_name rely on just below. Covers both
    # branches above (flat atom text, or the route-aware moments render) with one change, since
    # the route-aware branch otherwise never sees `content_seed` again once `is_route_aware` is
    # True.
    base_seed = seed_text
    seed_text = _seed_with_facts(base_seed, facts_text)

    # AA-771 (S234) — non-blog channels only (the blog prompt stays byte-identical): the register
    # spec (LinkedIn), the brand's voice in place of the channel style, and the sanitised brief.
    spec = None
    if channel_style["channel"] != "blog":
        spec = channel_spec(channel_style["channel"], brand_audience)
        channel_style = apply_spec(channel_style, spec)
        angle = {**angle, "best_final_style": sanitize_best_final_style(angle["best_final_style"],
                                                                        brand_audience)[0]}
    # AA-790 round 9 — the brief the writer reads keeps only what the seed supports (off: the same angle object).
    angle = ground_angle(angle, f"{seed_text}\n\n{content_seed}", brief_grounding)
    if spec is not None:
        voice = ", ".join(brand_audience.get("voice") or []) or "the voice of the BRAND block below"
        style_line = f"VOICE (from the brand; the channel and the angle never override it): {voice}"
    else:
        style_line = f"CHANNEL STYLE: {channel_style['style']}"
    lines = [
        f"CHANNEL: {channel_style['display_name']}",
        f"CHANNEL USE CASE: {channel_style['use_when']}",
        f"CHANNEL STRUCTURE: {channel_style['structure']}",
        style_line,
        f"CHANNEL AVOID: {channel_style['avoid']}",
        "",
        f"GOAL: {goal['name']}. {goal['description']}",
        f"WRITING METHOD FOR THIS GOAL: {goal['logic']}",
        "",
        render_brand_block(brand_audience),
        # AA-800 — the word layers for THIS brand: platform truth never, one stock superlative at most,
        # its declared signature words allowed, service-level claims only from the seed.
        t9_words_line(brand_audience),
        # AA-919 (WM-18 / WM-20) — the writing-memory slot `t9_tenant` of the resolved release, right after the
        # brand's words line; [] for release 0 and without memory (byte-identical prompt).
        *(memory_lines or []),
        "",
        f"SELECTED ANGLE: {angle['name']}",
        f"WHY THIS ANGLE WORKS: {angle['why_it_works']}",
        f"ANGLE'S BEST FINAL STYLE: {angle['best_final_style']}",
        "",
        f"CALL TO ACTION TO INCLUDE: {cta}",
        "",
        f"CONTENT SEED (the only source of facts, together with its own FACTS section if one is "
        f"present below; do not add facts beyond either):\n{_seed_with_facts(base_seed, facts_text, fence)}",
    ]
    if destination:
        lines.insert(-2, f"DESTINATION: {_pf.fence('destination', destination, on=fence)}")
    if trip_name:
        lines.insert(-2, f"TRIP: {_pf.fence('trip_name', trip_name, on=fence)}")
    if scope:
        lines.insert(-2, scope)
    if spec is not None:
        lo, hi = spec.target_words
        lines.insert(5, (
            f"LENGTH AND SHAPE: {lo}–{hi} words (never more than {spec.words[1]}). The first line is one sentence "
            f"of at most {spec.first_line_max} characters, followed by a blank line. At most {spec.hashtags_max} "
            "hashtags, all on the last line, spelled exactly as the place names in the content seed. Do not open "
            "with \"There is …\" or \"There's a …\"."))
    if sibling_openers and channel_style["channel"] != "blog":
        lines.insert(-2, "EARLIER PIECES FROM THIS BRIEF OPENED WITH (do not reuse these sentences or their "
                         "construction):\n" + "\n".join(f"- {o}" for o in sibling_openers))
    if lead_focus and channel_style["channel"] != "blog":
        # AA-790 (S251) — six LinkedIn posts from one request all opened on the same fact
        lines.insert(-2, "LEAD WITH THIS FACT FROM THE CONTENT SEED (other pieces from this brief lead with other "
                         f"facts; open on it in your own words, then build the post around it): "
                         f"{_pf.fence('lead_focus', lead_focus, on=fence)}")
    if search_questions and channel_style["channel"] == "blog":
        # AA-779 — People Also Ask questions for this piece's own places (quality_gates.paa_for_scope),
        # after the CONTENT SEED so the lines.insert(-2, …) positions above are unchanged.
        lines.append("\nSEARCH QUESTIONS (what readers search for about these places; for the FAQ only, "
                     "and only when a CONTENT SEED or FACTS fact answers one):\n"
                     + _pf.fence("search_questions", "\n".join(f"- {q}" for q in search_questions), on=fence))
    # AA-790 round 10 — the traveller's practical questions with the seed's own answers; '' when the mode is off.
    checklist = checklist_block(reader_checklist, content_seed=content_seed, channel=channel_style["channel"],
                                route_segments=route_segments if is_route_aware else None, facts_text=facts_text,
                                search_questions=search_questions if channel_style["channel"] == "blog" else None)
    if checklist:
        lines.append("\n" + checklist)
    if revision_feedback:
        lines.append(
            "\nPREVIOUS ATTEMPT FAILED QUALITY REVIEW. Fix EXACTLY these issues, preserve "
            "everything else that was already working:\n- " + "\n- ".join(revision_feedback)
            # AA-768 — the pilot's rewrites swapped one unsupported number for another; say how
            # a grounding/fact-check failure is fixed, not just that it failed.
            + "\nFor a sentence flagged as stating a number or claim the content seed does not "
            "contain: remove that number or claim (rewrite the sentence without it). Never "
            "replace it with a different number or claim that is also missing from the content "
            "seed, and do not add new numbers anywhere else in the piece."
            # AA-1077 round 2 (S278 trial 6610ac8d) — a lengthen fix copied its own feedback's source labels into the
            # text ("The source notes name deer, birds, leopards"): every fix says nothing about where facts come from.
            + "\nNever mention where a fact comes from: no \"the source\", \"the notes\", \"the seed\", \"the "
            "facts\" or \"the itinerary says\"; state the fact itself."
        )
    prompt = "\n".join(lines)
    if channel_style["channel"] != "blog":
        prompt += SOCIAL_AUDIENCE_RULE  # AA-790 (S251) — Terra LinkedIn read like an encyclopedia entry
    # AA-790 round 2 — every channel: the PACE (energetic brand) / RESTRAINT (calm brand) line from the brand's voice
    prompt += brand_voice_rule(brand_audience)
    # AA-790 round 6 — the BRAND TEXTURE block (momentum / atmosphere / observation) for a non-family pack with a
    # texture signal; '' otherwise, so a pack without one keeps its round-5 prompt byte for byte.
    prompt += brand_texture_rule(brand_audience, channel_style["channel"])
    # AA-790 round 4 — a family brand (voice / brand type): the family in every section, from seed facts only.
    # Round 5: the children / parents in the seed's own moments, warmth from its pace cues; one moment in a short post.
    prompt += family_presence_rule(brand_audience, channel_style["channel"])
    if channel_style["channel"] in PLAIN_TEXT_CHANNELS:
        prompt += _PLAIN_TEXT_INSTRUCTIONS
    if channel_style["channel"] == "blog":
        prompt += (
            _BLOG_FORMAT_INSTRUCTIONS_ROUTE if is_route_aware
            else _BLOG_FORMAT_INSTRUCTIONS.format(atom_id=atom_id or "atom")
        )
        if focus_on_walk:
            prompt += _WALK_FOCUS_RULE  # AA-741 (S271 review) — a Segment-grain walk is about its own moment
        # AA-741 (S271) — the blog's length and one-pass budget, write and rewrite alike.
        prompt += _blog_length_instructions()
        if claim_rule:
            prompt += _BLOG_CLAIM_RULE  # AA-1169 — the first draft's claim check (setting cis.t9.blog_claim_rule)
        # AA-514 — every blog response is the JSON envelope, revision or not.
        prompt += _SEO_ENVELOPE_INSTRUCTIONS.format(
            keyword_line=_keyword_line(keyword) + _keyword_place_note(keyword, content_seed, claim_rule))
    return prompt


__all__ = ["SYSTEM_PROMPT", "build_user_prompt", "PLAIN_TEXT_CHANNELS"]
