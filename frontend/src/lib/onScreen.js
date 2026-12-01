// @ts-check
// The camera screens speak the full sentence but show a short one: read from 2 to 3 metres, a long
// message wraps onto several lines and its corner card grows over the person (FullScreen.jsx).
// Keys are the spoken messages (lib/pose/framing.js, lib/session/liveSession.js); anything not listed is shown as it is.
const SHORT = {
  "Only one person in view, please": "One person only, please",
  "Step back a little so we can see your head": "Step back a little",
  "Step back a little so we can see your feet": "Step back a little",
  "Step back a little so we can see all of you": "Step back a little",
  "Take a small step to your left": "Step to your left",
  "Take a small step to your right": "Step to your right",
  "Take a small step to your left, to the middle": "Step to your left",
  "Take a small step to your right, to the middle": "Step to your right",
  "Tilt the laptop screen forward a little": "Tilt the screen forward",
  "Tilt the laptop screen back a little": "Tilt the screen back",
  "Put the laptop on a level table": "Use a level table",
  "Turn on a light, or open the curtains": "Turn on a light",
  "Stand tall and still in front of your chair": "Stand tall and still",
  "Stand tall and still with your arms by your sides": "Stand tall and still",
  "Stand tall and still with both feet down": "Stand tall and still",
  "I can’t see you. Step back into view.": "I can’t see you",
  "Go back to your spot, so I can count": "Go back to your spot",
  "Step back to the middle of the screen": "Step to the middle",
  "Checking your movement. This attempt has not been counted yet.": "Checking your movement",
  "Count paused. Adjust your movement and try again.": "Count paused. Adjust and try again.",
  "Learning your movement. These reference attempts do not count toward your target.": "Learning your movement",
};

export const onScreen = (message) => SHORT[message] ?? message;
