# Loyalty carousel live DOM diagnostic

Purpose: identify the actual Loyalty tier carousel/rail on an authenticated portal page before implementing traversal. This is **read-only reconnaissance**. It does not click, scroll, navigate, change account state, or submit data anywhere.

## How to run

1. Open the rewards portal in a normal browser session and sign in.
2. Navigate to the Loyalty Program page.
3. Open browser Developer Tools → Console.
4. Paste the complete snippet below and press Enter.
5. Copy the returned JSON object and provide it with any console error. Do not include cookies, request headers, storage values, or screenshots containing account credentials.

Run it on the Loyalty page at its initial/leftmost position. Do not manually move the carousel first.

## Diagnostic snippet

```javascript
(() => {
  const norm = (v) => String(v || "").replace(/\s+/g, " ").trim();
  const cards = [...document.querySelectorAll("[data-slider-item-id]")].filter((el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.display !== "none"
      && s.visibility !== "hidden" && Number(s.opacity || "1") > 0;
  });

  const nodeIds = new WeakMap();
  let nextId = 1;
  const idFor = (el) => {
    if (!nodeIds.has(el)) nodeIds.set(el, `n${nextId++}`);
    return nodeIds.get(el);
  };
  const describe = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    const children = [...el.children];
    const directCardCount = children.filter((child) =>
      child.matches("[data-slider-item-id]")).length;
    const descendantCards = el.querySelectorAll("[data-slider-item-id]").length;
    const buttons = [...el.querySelectorAll("button,[role='button'],[role='tab']")];
    return {
      node: idFor(el),
      tag: el.tagName.toLowerCase(),
      class: norm(typeof el.className === "string" ? el.className : "").slice(0, 180),
      testid: el.getAttribute("data-testid"),
      role: el.getAttribute("role"),
      ariaLabel: el.getAttribute("aria-label"),
      rect: {
        x: Math.round(r.x), y: Math.round(r.y),
        width: Math.round(r.width), height: Math.round(r.height)
      },
      display: s.display,
      flexDirection: s.flexDirection,
      overflowX: s.overflowX,
      scrollSnapType: s.scrollSnapType,
      clientWidth: el.clientWidth,
      scrollWidth: el.scrollWidth,
      scrollLeft: Math.round(el.scrollLeft * 100) / 100,
      maxScrollLeft: Math.max(0, el.scrollWidth - el.clientWidth),
      directChildCount: children.length,
      directCardCount,
      descendantCardCount: descendantCards,
      visibleCardCount: [...el.querySelectorAll("[data-slider-item-id]")].filter((card) => {
        const cr = card.getBoundingClientRect();
        return cr.width > 0 && cr.height > 0
          && cr.right > r.left && cr.left < r.right
          && cr.bottom > r.top && cr.top < r.bottom;
      }).length,
      controls: buttons.slice(0, 12).map((button) => ({
        tag: button.tagName.toLowerCase(),
        text: norm(button.innerText || button.textContent).slice(0, 50),
        ariaLabel: button.getAttribute("aria-label"),
        title: button.getAttribute("title"),
        disabled: !!button.disabled
          || button.getAttribute("aria-disabled") === "true"
      }))
    };
  };

  const ancestors = new Map();
  for (const card of cards) {
    let node = card;
    for (let depth = 0; node && depth <= 8; depth++, node = node.parentElement) {
      if (!ancestors.has(node)) ancestors.set(node, { depth, cardKeys: [] });
      ancestors.get(node).cardKeys.push(card.getAttribute("data-slider-item-id"));
    }
  }

  const candidates = [...ancestors.entries()].map(([el, info]) => {
    const details = describe(el);
    const styleSuggestsRail = /^(auto|scroll|overlay)$/.test(details.overflowX)
      || details.scrollWidth > details.clientWidth + 2
      || (details.display.includes("flex") && details.flexDirection === "row");
    return {
      ...details,
      nearestCardAncestorDepth: info.depth,
      cardKeys: [...new Set(info.cardKeys)],
      styleSuggestsRail
    };
  }).sort((a, b) =>
    Number(b.styleSuggestsRail) - Number(a.styleSuggestsRail)
    || b.descendantCardCount - a.descendantCardCount
    || a.nearestCardAncestorDepth - b.nearestCardAncestorDepth
  );

  return {
    diagnostic: "loyalty-carousel-dom-v1",
    pagePath: location.pathname,
    pageTitle: document.title,
    viewport: { width: innerWidth, height: innerHeight },
    cardCountVisibleAtCurrentPosition: cards.length,
    cards: cards.map((card) => {
      const r = card.getBoundingClientRect();
      return {
        key: card.getAttribute("data-slider-item-id"),
        rect: {
          x: Math.round(r.x), y: Math.round(r.y),
          width: Math.round(r.width), height: Math.round(r.height)
        }
      };
    }),
    ancestorCandidates: candidates.slice(0, 30)
  };
})();
```

## Interpretation and safety

- The output describes only the current DOM and current position. It does **not** prove the full carousel inventory or either boundary.
- A candidate is not accepted as the rail merely because it has horizontal overflow. We must correlate it with the tier cards and then prove movement and both endpoints using observed geometry.
- If there are no cards, multiple plausible rails, or no unambiguous rail candidate, stop and inspect rather than guessing.
- The next diagnostic pass will be designed only after reviewing this output. Any traversal must remain read-only and must verify the left and right boundaries, including lazy-mounted cards, before claiming complete inventory.
