---
name: MoveMint
description: Home exercise coaching for older adults; every day is a short, well-signed route.
colors:
  ground: "#f5f1e6"
  ground-deep: "#ebe5d4"
  ink: "#102341"
  ink-soft: "#34445f"
  mint: "#065c4a"
  mint-deep: "#044536"
  mint-pale: "#d5e9e0"
  vermilion: "#a3300f"
typography:
  signage:
    fontFamily: "Atkinson Hyperlegible Next, ui-sans-serif, system-ui, sans-serif"
    fontSize: "4.5rem"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "-0.03em"
    fontFeature: "\"tnum\", \"lnum\""
  display:
    fontFamily: "Atkinson Hyperlegible Next, ui-sans-serif, system-ui, sans-serif"
    fontSize: "3rem"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: "-0.02em"
  title:
    fontFamily: "Atkinson Hyperlegible Next, ui-sans-serif, system-ui, sans-serif"
    fontSize: "2rem"
    fontWeight: 700
    lineHeight: 1.2
  lead:
    fontFamily: "Atkinson Hyperlegible Next, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.5rem"
    fontWeight: 400
    lineHeight: 1.4
  body:
    fontFamily: "Atkinson Hyperlegible Next, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 400
    lineHeight: 1.5
rounded:
  control: "1rem"
  marker: "0.375rem"
  full: "9999px"
spacing:
  gutter-phone: "24px"
  gutter: "40px"
  stack-phone: "24px"
  stack: "40px"
components:
  button-primary:
    backgroundColor: "{colors.mint}"
    textColor: "{colors.ground}"
    typography: "{typography.title}"
    rounded: "{rounded.control}"
    padding: "0 32px"
    height: "96px"
  button-primary-hover:
    backgroundColor: "{colors.mint-deep}"
  button-secondary:
    backgroundColor: "{colors.ground}"
    textColor: "{colors.ink}"
    typography: "{typography.lead}"
    rounded: "{rounded.control}"
    padding: "0 28px"
    height: "64px"
  button-secondary-hover:
    backgroundColor: "{colors.ground-deep}"
  button-danger:
    backgroundColor: "{colors.vermilion}"
    textColor: "#ffffff"
    rounded: "{rounded.control}"
    height: "64px"
  header-bar:
    backgroundColor: "{colors.mint}"
    textColor: "{colors.ground}"
    height: "96px"
  nav-item-active:
    backgroundColor: "{colors.ground}"
    textColor: "{colors.mint}"
    rounded: "{rounded.control}"
    height: "64px"
  stop-next:
    backgroundColor: "{colors.mint-pale}"
    textColor: "{colors.mint}"
    rounded: "{rounded.full}"
    size: "112px"
---

# Design System: MoveMint

## Overview

**Creative North Star: "The Daily Route"**

Every day is a short trip with stops. Each patient screen answers three questions before anything else: where am I, what is done, and what is the next stop. The look comes from the confident flat modernism of Expo 67 and Canadian public design that this audience grew up with: bold flat colour fields, sturdy geometric pictograms, signage-scale numerals. The wayfinding comes from transit maps: a route line, stops that fill in, and the next stop always named.

The audience is older adults exercising at home, two to three metres from a laptop webcam, often with low vision and low confidence with technology. Density is low and scale is large. Each screen has one obvious action, everything is written in plain words, and nothing relies on colour alone. The system refuses the default health-app look: white cards, soft teal, progress rings, streaks and badges. It also refuses busy, hard-to-navigate or unprofessional screens.

**Key Characteristics:**
- Committed palette: a deep mint field for the header bar and the primary action, on a warm low-glare ground, with navy ink.
- Atkinson Hyperlegible Next everywhere, bold for anything that must be read from across the room.
- The route line is the signature: plans, sessions and progress are drawn as stops on a line.
- Flat. No decorative shadows, gradients or glass.
- One authored motion: only the route segment just earned draws in.

## Colors

A small committed palette: one saturated mint that carries the shell and the action, warm paper neutrals, and navy ink. Every text pairing meets AAA (7:1).

### Primary
- **Station Mint** (#065c4a): the header bar, the primary button, the travelled route track, done stops, the active nav item's text. Ground text on it reads at 7.05:1.
- **Deep Mint** (#044536): hover and pressed states of mint surfaces only.
- **Pale Mint** (#d5e9e0): fill of the current ("Next") stop. Mint on it reads at 6.28:1, so it is used for pictograms and borders, not small text.

### Tertiary
- **Signal Vermilion** (#a3300f): reserved for Stop, Pause-to-stop and "I feel unwell". White text on it reads at 7.0:1.

### Neutral
- **Warm Ground** (#f5f1e6): the page. Warm and low-glare for daytime living rooms, never pure white.
- **Deep Ground** (#ebe5d4): hover fills on neutral controls and the scrollbar track.
- **Navy Ink** (#102341): all primary text, focus rings, secondary-button borders (13.9:1 on ground).
- **Soft Ink** (#34445f): secondary text, dashed "still to travel" track, later stops (8.7:1 on ground). Secondary text is tinted navy, never grey.

### Named Rules
**The Vermilion Is For Stopping Rule.** Vermilion never decorates. It appears only on actions that stop or pause exercise or report feeling unwell, so it always means "stop".

**The Never-Colour-Alone Rule.** Every state carried by colour is also written in words and shown by shape: a check plus "Done", a ring plus "Next", an open circle plus "Later".

## Typography

**Display, Body and Label Font:** Atkinson Hyperlegible Next (self-hosted variable woff, weights 200–800, OFL), fallback ui-sans-serif, system-ui.

**Character:** a typeface designed for low-vision readers, with distinct letterforms (slashed zero, open counters). Set bold and large, it reads like public signage rather than an app.

### Hierarchy
- **Signage** (700, 4.5rem / 72px, line-height 1, -0.03em, tabular numerals): counts readable across the room, such as "1 of 3 done". Numbers only.
- **Display** (700, 3rem / 48px, line-height 1.1, -0.02em): screen greeting and page titles, and the all-done celebration.
- **Title** (700, 2rem / 32px, line-height 1.2): section headings and primary-button labels.
- **Lead** (400 or 700, 1.5rem / 24px, line-height 1.4): dates, stop names, nav labels, supporting statements.
- **Body** (400, 1.25rem / 20px, line-height 1.5): the floor for all patient text. Phone nav labels may drop to 18px.

### Named Rules
**The Across-the-Room Rule.** On the camera screens, anything meant to be read from where the patient stands is at least 48px and sized by the window height (see Camera Screens). Buttons and links there are pressed up close, so they keep the normal sizes.

**The Twenty-Pixel Floor Rule.** No patient-facing text is set below 20px (18px for phone nav labels only). Clinician screens may use 14–16px body.

**The Big Zero Rule.** Never lead with a signage-size zero. Before anything is done, count what is planned ("3 exercises today").

## Layout

Content sits in a centred column up to 72rem (1152px), with 24px side gutters on phones and 40px from 640px up. The vertical stack uses 24px gaps on phones and 40px from 768px up. On laptops (1280×720, the primary device), the greeting, the route and the primary action must all fit in the first viewport.

Navigation is the same four destinations everywhere: Today, My Progress, Settings, Help (clinicians: Patients, Referral codes, Settings, Help). From 1024px up they sit in the mint header bar. Below 1024px they form a fixed 96px bottom bar. On short screens (max-height 540px, for example 200% zoom on a laptop), the bottom bar joins the page flow and a Help link appears in the header so help is never out of view.

The route line divides its width into equal columns, one per stop. The track runs from the first stop's centre to the last.

## Elevation & Depth

Flat by design. Depth comes from colour fields (the mint header, solid done stops) and from rings and outlines, never from shadows. The one layering effect is the fixed bottom bar, separated by a 2px navy rule at 15% opacity.

### Named Rules
**The Flat Sign Rule.** No box-shadows, gradients, glass or blur. A sign is printed, not floating.

## Shapes

Shapes are geometric: circles for stops and pictogram heads, round-capped strokes for limbs and icons. Controls have generously rounded corners (1rem). Pills are used only for the "Next" status. Borders are thick when they carry meaning: 5px stop rings, 4px secondary-button outline, 4px focus ring. The current stop gets a second ring (4px outline at a 4px offset), like an interchange marker.

## Components

### Buttons
- **Character:** big, plain and unmistakable; you could press them with a knuckle.
- **Shape:** rounded corners (1rem).
- **Primary:** mint with ground text, 96px tall when it is the hero action, title-size bold label. It leads with the exercise pictogram and ends with an arrow. Use it once per screen.
- **Secondary:** ground fill with a 4px navy border, navy text, 64px tall, lead-size bold label.
- **Danger:** vermilion with white text, 64px or taller. Stop and "I feel unwell" only.
- **Hover / Focus:** hover darkens the fill (Deep Mint or Deep Ground). Focus is a 4px navy ring at a 4px offset, ground-coloured on mint surfaces. Only `background-color` transitions, so the focus ring appears at full strength immediately.

### Logo
- **Mark:** the team's figure-in-a-scalloped-badge logo, traced to a single-colour SVG (`src/components/ui/Logo.jsx`; files in `src/assets/logo/`; the original artwork is kept as `movemint-logo-original.png`).
- **Colour:** always one flat colour from the palette. Warm Ground (#f5f1e6) on the mint header bar; Station Mint (#065c4a) on light grounds and as the favicon. The original light teal (#2bb997) is retired because it reads at only 2.2:1 on the warm ground.
- **Size:** 56px in the header, beside the "MoveMint" wordmark in title-size bold.

### Navigation
- **Header (1024px and up):** four items in the mint bar, each 64px tall, with icon and label. Inactive items are ground text; active is a ground pill with mint text. Clinician pages use a compact 64px bar with 48px items and 18px labels, and a wider page (up to 1280px), so their tables have room.
- **Bottom bar (phones and tablets):** four equal columns, 96px tall, with icon and label. Active is mint text with a solid 8px mint tab at the top edge (like the current line on a route map). Inactive is soft ink.

### Camera Screens (Find your spot and the exercise)
The patient is two to three metres away, so these screens are read like signs and used hands-free.
- **One view, full screen.** The camera fills the window and shows the whole picture (never cropped). Everything else sits in the four corners, where the body never is: the head is top middle and the feet are bottom middle. There is no layout choice.
- **Corners.** Top left: the one message (caption). Top right: Pause, I feel unwell, Help (and Back before anything is counted). Bottom left: the rep count with one dot per rep, or the count-in, the standing-still bar, or on Find your spot the Too close · Just right · Too far meter. Bottom right: the raised-hand "To stop" sign, "Camera on" and a "Turn camera off" link.
- **Sized by the window, not rem.** Captions `clamp(2.25rem, 7vh, 4.5rem)`; the count `clamp(6rem, 26vh, 14rem)` (about 190px on a 720px-tall laptop). The text-size setting does not shrink the camera.
- **Cards are solid** ground or mint with a 4px border, never see-through, so contrast holds over any room.
- **Stop** is on the Pause screen, and a hand held above the head stops hands-free. Pause and "I feel unwell" never move.
- **Words on screen** (captions) can be hidden in Settings, but only while sound is on, and safety words ("I can't see you", "Keep your hand up to stop", "Count paused…") always show. The count always shows.
- **Outline vs skeleton.** The "where to stand" outline is mint on a ground edge, dashed until they are in place, then solid and filled. The person's own skeleton is ground on an ink edge.
- **No big zero.** Before the first rep the count reads "10 to do".

### Route Line (signature)
- **Stops:** circles 112px across (80px on phones), each with its exercise pictogram. Done stops are solid mint with a ground pictogram and a check badge. The next stop is pale mint with a 5px mint ring plus an outer ring. Later stops are ground with a 5px soft-ink ring.
- **Track:** travelled track is a 16px solid mint bar; track still to travel is a 6px dashed soft-ink line. When every stop is done, the solid line runs on to a vertical terminus bar.
- **Labels:** stop name (lead, bold), target ("10 times"), and the status in words (Done / Next / Later).
- **Motion:** only the segment earned in the session just finished draws in (clip-path, 1100ms, expo ease-out). Everything else is drawn from the first paint. Disabled under reduced motion.

### Pictograms and Icons
Authored SVG on a 64-unit grid (icons on a 32-unit grid): solid circular heads and round-capped strokes, 6 units wide (torsos 9). No emoji or unicode glyphs. Each exercise in `src/data/exercises.js` has exactly one pictogram.

## Do's and Don'ts

### Do:
- **Do** give every screen exactly one primary mint action, and put it in the first viewport at 1280×720.
- **Do** show where the patient is on their route ("1 of 3 done", "Next") on any screen that has progress.
- **Do** write every status in words as well as colour and shape.
- **Do** keep patient text at 20px or above and touch targets at 56px or above.
- **Do** keep Help reachable from every screen at every zoom level.
- **Do** keep the camera screens to the corner layout: the middle of the picture belongs to the patient.
- **Do** theme browser surfaces: mint text selection, mint caret, mint scrollbar, navy focus rings.

### Don't:
- **Don't** use vermilion for anything except stopping or reporting feeling unwell.
- **Don't** add shadows, gradients, glass, progress rings, streaks or trophy badges.
- **Don't** add eyebrow or kicker labels above headings.
- **Don't** use grey for secondary text; use Soft Ink (#34445f).
- **Don't** force the route line onto screens with no sequence, such as Help or settings.
