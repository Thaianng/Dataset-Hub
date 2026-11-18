# Imagery and icons

A page looks made when it shows the real thing: the place, the food, the object, the hands at work, the product running. It looks generated when it shows a gradient box, a drawing of a loaf, a fake dashboard, or a heading with nothing under it. Decide what the page will show during the plan, because the layout depends on it.

## Contents

1. What fills a page, in order of preference
2. What each kind of subject wants
3. The product on the page: capture it, or build it honestly
4. Photographs: sourcing, placing, treating
5. Placeholders and slots
6. Icons
7. Logos
8. Illustration, diagrams and charts
9. Video, 3D and backgrounds
10. Technical requirements
11. Never

## 1. What fills a page, in order of preference

1. The user's own images and recordings. Ask for them at intake; they win every slot.
2. Captures of the real product, taken during the build whenever the product can be reached.
3. A faithful build of the product in HTML and CSS, only when nothing can be captured yet.
4. Licensed photographs that actually show the subject.
5. Type at full scale, when the subject is words or an idea.

A missing picture is a layout problem to solve with type, facts and structure. It is not a reason to add decoration.

## 2. What each kind of subject wants

| Subject | Leads with | Notes |
| --- | --- | --- |
| A place, food and drink, a physical object, a craft, an event, people at work | Photographs | The largest thing on the first screen is a photograph; two to four more carry the page |
| Software, an app, a developer tool | The product's own interface | One or two scene-setting photographs at most, each passing the deletion test |
| Docs, an API, a manifesto, an essay, a type-led brand | Type and code | One image at most, used large |
| A dashboard or tool | Its data and controls | No decorative imagery at all |

**The deletion test.** Remove the picture in your head. If the screen still says the same thing, the picture was mood, and it goes. A city at night, a laptop on a desk, a handshake and an abstract network all fail it.

**Balance.** Below the first screen, photographs take about a quarter to a third of a marketing page. Never two photograph-led sections in a row: follow a picture with a section made of type, figures, a table or the product. A page that is all photographs reads as a stock gallery; a page with none where the subject is physical reads as a brochure for nothing.

## 3. The product on the page: capture it, or build it honestly

**If the product exists, show the product.** Look for it before designing a mock: a URL in the brief, a dev server already running, a `dev` or `start` script in `package.json`, an app on the machine. Start it, put it in the state that tells the page's story (real-looking sample data, the one screen that does the job), and capture it.

```bash
# desktop window (needs Playwright in the project or via npx)
npx playwright screenshot --viewport-size=1440,900 http://localhost:3000 images/app-main.png
# phone view, at the device's own pixel density
npx playwright screenshot --device="iPhone 13" http://localhost:3000 images/app-phone.png
```

For a sharper desktop capture, take it from a short Playwright script with `deviceScaleFactor: 2`, or use the browser tool the session already has.

- Look at every capture before using it: no personal names, emails, tokens or file paths; no debug overlays; no error states unless the error is the point.
- Use several: the main screen in the hero, a detail cropped large further down, a second screen, the phone view. One view repeated three times is filler.
- Crop to the part that sells with `object-fit` and `object-position`. Text inside the capture must stay legible at its displayed size; never upscale.
- A terminal tool is shown by running it and setting its real output in a code block.

**Frame it plainly.** A capture sits in a simple frame with the page's radius and a faint inset outline. No drawn browser bar with traffic lights, no fake URL pill, no device bezel unless one real device frame genuinely helps (a phone app shown at phone size).

```css
.shot { border-radius: var(--radius-m); overflow: clip; outline: 1px solid oklch(20% 0.02 250 / 0.08); outline-offset: -1px; }
.shot img { display: block; width: 100%; height: auto; }
```

**Build it only when it cannot be captured.** For a product that does not exist yet, build its main screen in real HTML and CSS: real controls, at least eight elements, the brief's own nouns, the page's tokens. Sample values must read as samples (example.com, "Example Bakery", round plausible amounts) and never as a claim a visitor could take as true. Tell the user which screens to replace with captures later. A styled-box "dashboard" with invented charts standing as proof is a fake, and it is the single most recognisable generated hero.

## 4. Photographs: sourcing, placing, treating

**Sourcing.**

- The user's photographs first. Ask what exists.
- Otherwise, images with a clear licence: public domain or Creative Commons from sources such as Wikimedia Commons, or stock the user has an account for. Record the author and licence, and credit in one footer line where the licence requires it.
- Never write an image URL from memory, and never hotlink a stock site: links rot, and many stock sites restrict automated selection. If nothing verifiable is available, use a slot (section 5) and say so.
- Search for the subject's physical thing, not the category: "copper still in a small distillery", not "business".
- One decisive photograph beats five mediocre ones.
- Never use a photograph of a person as a stand-in for a customer, a team member or the author of a quote.

**Placing.**

- Big or not at all. A photograph spans at least half the grid and stands 440px tall or more, or runs full-bleed. At thumbnail size it reads as clip art, except in a true set (four dishes, six rooms), each with its fact.
- One subject per frame, cropped tight, with its visual weight leaning toward the text beside it.
- Vary ratio by position: 4:5 beside text, 16:9 or 21:9 across the width, 1:1 in a pair. Three equal frames only for a real set of three.
- Captions are facts in the label style (the dish and its price, the room and its hours), under or beside the picture. Not a description of what is visible, and not a credit.
- Text over a photograph follows the rule in `colour.md`: calm area, scrim or plate, contrast checked on the phone crop too.

**Treating.** Give all photographs on a page one treatment so mixed sources look like one set: natural, slightly warm, muted, monochrome, or a duotone in two of the page's colours. Apply it in CSS so the user's replacements inherit it.

```css
.photo img { filter: saturate(0.85) contrast(1.04); }                   /* muted */
.photo.mono img { filter: grayscale(1) contrast(1.08); }                /* monochrome */
.photo.duo { background: var(--accent); }
.photo.duo img { filter: grayscale(1) contrast(1.1); mix-blend-mode: multiply; } /* tint in the accent */
```

A duotone or tint flattens a pale subject (snow, a white wall) into an empty field; choose frames with tonal range and look at each through the treatment.

## 5. Placeholders and slots

When a picture is not available yet, leave a slot the user can fill without touching the layout.

- A slot has a real size (`aspect-ratio` or a fixed height), a name, and a note of what belongs there, in an attribute and in the handover, not printed on the page.
- A slot should show something where possible: a licensed stand-in or the built product. A slot showing only a tinted box is an empty picture.
- At most four or five slots on a page, and never a row of blank frames for things the page has no pictures of (a team, six venues). Set those as type: names, roles and facts in a list or table.
- No visible "image goes here", ratio labels or "sample" chips.
- List every slot in the handover with its size and what the real image should show.

```html
<figure class="photo" data-slot="hero" data-wants="the shopfront at opening time, landscape, 2400px wide" style="aspect-ratio: 3 / 2">
  <img src="images/hero.jpg" alt="The shopfront at opening time" width="2400" height="1600">
</figure>
```

## 6. Icons

- **One set, one style, one stroke weight** across the whole product. Mixing outlined and filled sets, or two libraries, is visible immediately. A sensible default is a 24px grid with a 1.5 to 2px stroke (Lucide, Phosphor, Heroicons, Tabler); use whichever the project already has.
- **Never an emoji or a Unicode symbol as an icon.** They render differently on every platform, cannot take the page's colour or weight, and read as unfinished.
- **Sizes on the set's grid:** 16, 20, 24 or 32px. A 24px icon scaled to 19 goes blurry. Optically, an icon beside text is about the text's cap height times 1.2 to 1.4.
- **Colour:** `currentColor`, so icons follow their text and states.
- **Alignment:** centred to the first line of text, with a gap of 6 to 8px. In a button, slightly less padding on the icon side.
- **Meaning:** an icon with visible text beside it is decoration (`aria-hidden="true"`). An icon alone is a control and needs an accessible name and a tooltip. Only a handful of icons are understood without a label (search, close, menu, settings, download, play); everything else gets words.
- **Restraint:** an icon is not required above every heading. Icons in coloured rounded tiles above feature titles are the stock feature grid. Use icons where they speed up recognition: navigation, actions, status, file types.
- **Real product marks** (a known app's logo in an integrations list) use the real mark in its real colours, from the brand's own kit; never redraw or tint them.
- Inline SVG or a sprite, not an icon font.

## 7. Logos

- The user's own logo, from their file. Never invent a brand mark; with no logo, set the name as a wordmark in the display face.
- A customer or partner logo row only with logos the user supplied and may use. One colour treatment for the row, 32 to 48px tall (20 to 28px in a footer), optically balanced rather than equal in pixel height, split evenly across rows.
- Give logos clear space of at least half their height.
- Do not place a logo on a busy photograph without a plate.

## 8. Illustration, diagrams and charts

- **Drawn illustration of the subject** (an object, a plant, a person, a skyline, a mascot) is almost never right when written in SVG by hand: it reads as generated at a glance. Use a photograph, the product, or type. Commissioned or supplied illustration is the user's material and welcome.
- **Stock illustration packs,** 3D blobs, isometric scenes and abstract networks say nothing about the subject.
- **Diagrams are different.** A diagram of a real system, a real process or real data, with labels, is information and a first-class medium. Draw it as SVG in the page's tokens: hairlines, the text face, one accent. If it could illustrate any company, it is decoration.
- **Charts** follow the data: one value is a large figure with a qualifier, not a one-bar chart; two to five values are a row of figures or horizontal bars; a series over time is a line; more than about seven categories is a table; parts of a whole are a stacked bar, not a pie or donut. One series in the accent, the rest neutral. Bars start at zero. One y-axis. No shadows, 3D or gradients in the marks. Real numbers only, or obviously sample data inside a product mock.
- **Counting marks** (a row of 30 dots for 30 days) are a device; set the number.

## 9. Video, 3D and backgrounds

- **Video:** the user's footage only. `autoplay muted loop playsinline` with a `poster`; under about 2MB for ten seconds; a visible pause control on any loop longer than five seconds; captions when it speaks; a still under reduced motion.
- **3D and WebGL** only when the product is three-dimensional and the visitor handles it, with a still fallback.
- **Backgrounds:** a flat token colour, a photograph, or a texture that belongs to the subject's material. Not mesh gradients, floating orbs, aurora, noise for its own sake, or a decorative grid with nothing measured on it.

## 10. Technical requirements

- `width` and `height` attributes (or `aspect-ratio`) on every image so nothing shifts as it loads.
- `alt` that conveys what the image tells the reader; `alt=""` when the image is decorative or its subject is named in adjacent text.
- `srcset` and `sizes` for anything large; modern formats (AVIF or WebP with a fallback).
- The largest image above the fold is not lazy and gets `fetchpriority="high"`; everything below is `loading="lazy"`.
- A hero or full-bleed image needs about 2400px on its long side to stay sharp at 1920; do not upscale smaller ones.
- Decorative SVG and canvas elements get `aria-hidden="true"`.
- Text is never baked into an image; it is live text over or beside it.
- Verify that every image file exists and loads before handing over.

## 11. Never

- An invented dashboard, chart or metric as proof.
- Stock faces beside quotes, or silhouettes for a team.
- A logo wall nobody supplied.
- Emoji as icons; two icon sets on one page.
- A hand-drawn browser or operating system window.
- An image URL written from memory.
- An image that zooms or rotates on hover.
- A photograph of someone else's interface on a screen.
- A caption that presents a stand-in as the user's own place, product or person.
