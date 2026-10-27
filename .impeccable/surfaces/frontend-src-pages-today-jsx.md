---
version: 1
slug: "frontend-src-pages-today-jsx"
primary_target: "frontend/src/pages/Today.jsx"
related_targets: []
---

# Surface brief: Patient Today screen

Scope: the patient app's home screen (`frontend/src/pages/Today.jsx`) and the shell it establishes (header bar, bottom nav, buttons, type, colour), which every later patient screen inherits. Visitor mode: Operate.

Audience and job: an older adult opens MoveMint at home to see today's exercises and start the next one with one obvious action. Success: they know at a glance what is done, what is next, and how to start, and finish a session feeling proud and capable.

Must not feel: busy or cluttered, hard to navigate, or unprofessional.

Constraints: PRODUCT.md accessibility rules (AAA body contrast, 18–20px+ text, 56–64px targets, 200% zoom, reduced motion, meaning never by colour alone). Sit-to-stand is the only live exercise; the route must handle 1 to 5 stops from an exercise registry. Mock data only.

## Direction contract

THESIS: Today's plan read like a well-signed transit route, drawn in the confident flat modernism of Expo 67 that this audience grew up with. Refuses the default health app: white cards, soft teal, progress rings, streaks.

OWN-WORLD: Committed palette. A deep mint-green field owns the header bar and the primary button; warm off-white ground (low glare, daytime living room); deep navy ink for text at 7:1+. Vermilion appears only for Stop and "I feel unwell". Flat colour, no gradients or shadows-as-decoration, generous square-ish radii. Atkinson Hyperlegible, bold, with signage-scale numerals. Each exercise has a bold geometric pictogram (circle, bar and block forms).

STORY: The patient sees their name and date, reads today's route, sees which stop is next, presses one huge button, and starts. Afterwards the stop is filled solid.

FIRST VIEWPORT: Mint header bar with "MoveMint" and a Help link. Below, "Good morning, Margaret" (32px+) and the date. The route line spans the width: pictogram stops connected by a thick mint line, done stops filled, the current stop ringed and labelled "Next", the count "1 of 3 done" in large numerals. Under it, the full-width primary button "Start: Sit to stand" (64px+ tall). The fixed bottom bar holds Today / My Progress / Help with icons and labels.

SIGNATURE: the route line with pictogram stops; the same line reappears as session progress and on My Progress.

FORM: fusion of grounded candidate 7 (Expo 67 Canadian modernism, assigned) and candidate 1 (transit wayfinding, Impeccable's pick), chosen by the user; Expo owns the world, transit lends the wayfinding signature. seed: seed:25381e883eb1bc87 (degraded roll, no challengers)

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
