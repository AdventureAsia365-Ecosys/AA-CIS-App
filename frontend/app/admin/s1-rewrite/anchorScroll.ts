// app/admin/s1-rewrite/anchorScroll.ts — AA-1307: the import result links to #tours-ready. The section is drawn after the
// page has loaded, and its rows later still, so it scrolls itself: once when drawn, once more when its rows are there.
// A person who scrolls, presses or types first is not pulled back. When it is over, the anchor leaves the address (the
// filters stay), so a Refresh, which draws the section anew, does not scroll again.

const PERSON = ["wheel", "touchmove", "pointerdown", "keydown"] as const;

type Win = Pick<Window, "location" | "history" | "addEventListener" | "removeEventListener">;

export interface AnchorScroll {
  to: (section: Pick<Element, "scrollIntoView"> | null, loaded: boolean) => void;
  cancel: () => void;   // the section left the page: stop listening, keep the anchor
}

export function anchorScroll(win: Win, anchor: string): AnchorScroll {
  let over = win.location.hash !== `#${anchor}`;
  const cancel = () => PERSON.forEach((type) => win.removeEventListener(type, finish, true));
  function finish() {
    over = true;
    cancel();
    win.history.replaceState(null, "", win.location.pathname + win.location.search);
  }
  if (!over) PERSON.forEach((type) => win.addEventListener(type, finish, { capture: true, passive: true }));
  return {
    to: (section, loaded) => {
      if (over) return;
      section?.scrollIntoView();
      if (loaded) finish();
    },
    cancel,
  };
}
