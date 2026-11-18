# Self-critique with screenshots

The thread that wrote the code is the weakest judge of the result. It remembers what it intended and sees that instead of what rendered. A screenshot is evidence; "I set the padding to 24px" is not. Run this pass before handing over any new or restyled UI.

This is a builder's check on its own fresh work. A full review of an existing interface (accessibility audit, heuristics, hardening) is the job of `ui-audit`.

## Contents

1. Capture
2. Validate the captures
3. The look, in order
4. Score the page
5. Fix in batches
6. A second pair of eyes
7. What to report

## 1. Capture

Take full-page screenshots at three widths, plus the first screen alone at the two that matter most.

| Shot | Viewport | Why |
| --- | --- | --- |
| Desktop, first screen | 1440x900 | what most reviewers see first |
| Desktop, full page | 1440 wide | rhythm, section mass, repetition |
| Laptop, first screen | 1280x800 | the floor check: headline, sentence and action visible |
| Phone, full page | 390x844 | stacking order, overflow, wrapped controls |
| Wide, first screen | 1920x1080 | container cap, gutters |
| Tablet, full page | 768x1024 | the in-between that breaks most often |
| Scroll frames (expressive and showpiece pages) | 1440x900, every three quarters of a screen, with motion and again with reduced motion | which frame is memorable; whether sequences run; whether the still state is complete |

Add dark mode if the page has two modes, and one shot per important state for product UI (empty, loading, error, a long list).

Use whatever the session has, in this order: a browser tool already available to the agent; the project's own Playwright or Puppeteer; the Playwright command line.

```bash
# serve a static page first if needed
python3 -m http.server 8080 --directory . >/dev/null 2>&1 &

npx playwright screenshot --viewport-size=1440,900 http://localhost:8080/ shots/desktop-fold.png
npx playwright screenshot --viewport-size=1440,900 --full-page http://localhost:8080/ shots/desktop-full.png
npx playwright screenshot --viewport-size=1280,800 http://localhost:8080/ shots/laptop-fold.png
npx playwright screenshot --viewport-size=390,844 --full-page http://localhost:8080/ shots/phone-full.png
npx playwright screenshot --viewport-size=1920,1080 http://localhost:8080/ shots/wide-fold.png
npx playwright screenshot --viewport-size=1440,900 --color-scheme=dark --full-page http://localhost:8080/ shots/desktop-dark.png
```

For states that need interaction (an open menu, a focused field, an error), a short script is more reliable than a command line:

```js
// shots.mjs: node shots.mjs http://localhost:8080/
import { chromium } from 'playwright';
const url = process.argv[2];
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' });
await page.goto(url, { waitUntil: 'networkidle' });
await page.screenshot({ path: 'shots/desktop-full.png', fullPage: true });
await page.keyboard.press('Tab'); await page.keyboard.press('Tab');
await page.screenshot({ path: 'shots/focus.png' });           // is the focus ring visible?
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
console.log('horizontal overflow px:', overflow);             // must be 0
await page.setViewportSize({ width: 320, height: 700 });
console.log('overflow at 320:', await page.evaluate(() => document.documentElement.scrollWidth - innerWidth));
await browser.close();
```

For an expressive or showpiece page, a full-page image hides exactly what matters: what each screen looks like as the visitor meets it, mid-sequence. Capture the viewport at steps down the page, once with motion and once reduced:

```js
// frames.mjs: node frames.mjs http://localhost:8080/
import { chromium } from 'playwright';
const url = process.argv[2];
const browser = await chromium.launch();
for (const motion of ['no-preference', 'reduce']) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: motion });
  await page.goto(url, { waitUntil: 'networkidle' });
  await page.waitForTimeout(1500);                                  // let the entrance finish
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  for (let y = 0, i = 0; y < height; y += 675, i++) {               // three quarters of a screen per step
    await page.evaluate((top) => window.scrollTo(0, top), y);
    await page.waitForTimeout(400);
    const kind = motion === 'reduce' ? 'still' : 'motion';
    await page.screenshot({ path: `shots/frame-${kind}-${String(i).padStart(2, '0')}.png` });
  }
  await page.close();
}
await browser.close();
```

Add one more pass with scripts off (`browser.newContext({ javaScriptEnabled: false })`) for the first screen and each set piece: everything must still be visible. To judge the entrance itself, capture three frames in the first second (at 100ms, 400ms and 900ms after load) and check the headline is readable in the first.

If no browser can run in the environment, do not pretend. Read the CSS for the mechanical floor items, state clearly in the handover that nothing was seen rendered, and ask the user to open the page and send a screenshot.

## 2. Validate the captures

A bad capture leads to "fixing" things that were not broken.

- Open every image and confirm it shows what its name says: not blank, not a loading state, not the wrong route.
- Entrance animations must have finished or be disabled (capture with reduced motion). An element still at `opacity: 0` looks like a missing element. On an expressive page, capture both: the moving version after it settles, and the reduced-motion version.
- Web fonts must have loaded. A screenshot in the fallback face tells you nothing about the type. If fonts cannot load in the environment, say that the type was judged in fallback.
- Images must have loaded; a broken image is a finding, not a capture fault.
- Full-page shots start from the top of the document.

## 3. The look, in order

Go through the screenshots in this order. Earlier checks decide whether later ones matter.

**a. Does it do its job?** Look at the 1280x800 first screen for five seconds, then look away. What is this, who is it for, and what should I do? If the answer needs the scroll, the first screen has failed. For product UI: could the user start their task from this screen? For a reading page: can the reader tell where they are and start reading?

**b. Squint.** Blur your view of the desktop full-page shot (or scale it down to a thumbnail). Is there one clear first thing per screen? A rhythm of heavy and light sections? Or an even texture of similar boxes? In a thumbnail strip, any two neighbouring sections that look the same are a template.

**c. The plan.** Hold the screenshot against the written plan. Is the one memorable idea actually the strongest thing on the first screen? Is the palette on screen the palette named, in the proportion named? Is the display face rendering, at the size planned? Plans erode during building; this is where to catch it.

**The memorable frame (expressive and showpiece).** Lay the scroll frames side by side. Which single frame would a visitor remember tomorrow, and could describe to someone else? If none stands out, the page is not done, whatever else passes: go back to the wow budget in `ambition.md`, not to the pixels. Then check each budget line against the frames with the plan's own numbers: the display type at the stated size, a ground that really commits, three planes that overlap, the scroll sequence visibly under way in the mid-sequence frames, the still frames complete with nothing missing. Put a competitor's name on the strongest frame; if it still works, the moment came from an effect and not from the subject.

**d. The floor.** Walk the floor list in the skill's main file against the render, not the code:

- Tab through the page: is focus always visible, in a sensible order, never hidden under a sticky header?
- Phone and 320px: any sideways scroll, any button label wrapping, any text touching the screen edge, anything missing that desktop shows?
- 1920: did the container hold while the margins grew?
- Contrast: compute the pairs that look doubtful, especially muted text on tinted bands, text on the accent, placeholder text, and anything over a photograph.
- Reduced motion and no JavaScript: is everything still visible?
- Is every number, quote, logo and name real?

**e. The tells.** Scan the first screen, then the whole page, against the tells table and `tells.md`. Count them. For each: is it a choice the brief asked for, or a default? Also run the mechanical scan at the end of `tells.md` on the source.

**f. Detail, one screen at a time.** Scroll the desktop shot screen by screen.

- Alignment: do left edges agree from navigation to footer? Are baselines of neighbouring text aligned? Is anything a few pixels off?
- Spacing: is there more room above each heading than below? Are gaps between groups larger than gaps within them? Is any box cramped (text close to its edge)?
- Type: any stranded last word in a heading? Any line longer than about 75 characters? Any heading under-sized for its section? Any text under 14px that is meant to be read?
- Colour: where does the eye go first, and is that the primary action? Is the accent on anything that is not an action, a selection or a state?
- Consistency: one primary button style, one radius per level, one icon weight, one card recipe, one link style?
- Imagery: every picture loaded, large enough, on its subject? Any empty tinted boxes?
- Edges: the navigation at the top of each screen as you scroll; the last row of every grid (an orphan?); the footer.

**g. Stress.** Change the content and look again: the longest plausible headline and name, an empty list, a list of fifty, a number with seven digits, a German or Vietnamese string 40% longer. Layouts that only work with the sample content are not finished.

**h. Remove one thing.** Before leaving, find the decoration that does no work (a badge, a divider, a second button, an icon, a background shape) and take it out. If nothing can go, look once more.

## 4. Score the page

Score one to five on six axes, plus a seventh on expressive and showpiece pages. Anything under three means revise before handing over. Name the weakest axis and the fix taken; if everything scores five, say what was cut to earn it. Do not invent a weakness to look rigorous.

| Axis | 3 | 5 |
| --- | --- | --- |
| Idea | has a tone | has a point a reader could describe and disagree with |
| Hierarchy | needs a second look | survives the squint |
| Specificity | fits the category | could belong to no other subject |
| Execution | two or three loose details | every floor item holds, edges and spacing exact |
| Restraint | one decoration too many | something you liked was removed |
| Impact (expressive, showpiece) | bold in places, but no frame stands out | one frame a visitor would describe tomorrow, and it could only be this subject |

On an expressive page restraint and impact are not opposites: restraint means nothing generic and nothing that does no work, not nothing loud.
| Honesty | nothing invented, some blanks unexplained | every fact real or visibly a blank, all listed |

For product UI, read "Idea" as "the screen is organised around the tool's real object" and add a seventh question: are all four states of every data region drawn?

## 5. Fix in batches

- Collect everything one look reveals, fix it all, then capture again. A screenshot after every tweak wastes time and loses the overview.
- Fix causes, not symptoms: if three headings are cramped, the spacing token or the section rule is wrong, not three margins.
- Two rounds is normal. If a third round is still finding structural problems (the first screen does not work, sections have no mass, the palette is fighting the content), stop adjusting and return to the plan.
- Re-capture the same viewports after fixing, and compare with the previous shots so a fix in one place has not broken another.
- After the last fix, run the contrast computation and the overflow check once more. Late edits are where regressions hide.

## 6. A second pair of eyes

For anything substantial, a reviewer with no memory of the build catches what the builder cannot. If a sub-agent can be started, give it only: the screenshots, the page source path, the brief, the written plan, and this file with `tells.md`. Do not give it the build conversation; a reviewer that inherits the reasoning inherits the blind spots. Ask for an ordered list of material problems with evidence (which screenshot, where), not a score and not praise.

Then judge each finding against a fresh capture yourself: resolved, partly, or not, with a reason. A fabricated "all checks passed" is worse than an honest open item.

When no sub-agent is available, leave the work, re-read the brief, and look at the screenshots again cold before deciding it is done.

## 7. What to report

In the handover, in a few lines:

- Which viewports and modes were captured and looked at, and which were not.
- On an expressive or showpiece page: the frame judged most memorable, each wow budget line as verified or not, and whether the reduced-motion and no-script states were seen.
- The scores, the weakest axis, and what was done about it.
- Tells that remain because the brief asked for them.
- Contrast ratios for the main text pairs.
- Open items: anything that could not be verified (fonts in fallback, no browser, a state that could not be reproduced), and every blank the user must fill.
