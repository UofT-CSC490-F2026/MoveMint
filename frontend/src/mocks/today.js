// Fictional demo data. "Margaret" is not a real patient.
// The backend has no users, plans or adherence yet, so the Today screen is fully mocked.

const DAY_IDS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
/** Tomorrow's day of the week, e.g. "fri": a day that isn't today. */
const otherDay = () => DAY_IDS[(new Date().getDay() + 7) % 7];
const localDate = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
};

// Each item has its prescription, like GET /api/today (see lib/prescription.js).
const item = (exerciseId, target, minutes, prescription = {}) => ({
  exerciseId,
  target,
  minutes,
  sets: 1,
  side: null,
  position: null,
  load: null,
  restSeconds: null,
  daysOfWeek: null,
  ...prescription,
});

const baseItems = [
  item("arm_abduction", { reps: 10 }, 2, { position: "seated" }),
  item("sit_to_stand", { reps: 10 }, 3),
  item("side_leg_raise", { reps: 10 }, 2, { position: "standing_with_support" }),
];

const withStatus = (doneCount) =>
  baseItems.map((item, index) => ({
    ...item,
    status: index < doneCount ? "done" : index === doneCount ? "next" : "later",
  }));

// "locked": not introduced in clinic yet (GET /api/today), so it can't be started at home.
const withLocked = (lockedIds) => {
  let nextGiven = false;
  return baseItems.map((item) => {
    if (lockedIds.includes(item.exerciseId)) return { ...item, status: "locked" };
    const status = nextGiven ? "later" : "next";
    nextGiven = true;
    return { ...item, status };
  });
};

// Pick a state with ?state=... in the address bar while designing.
export const TODAY_STATES = {
  inProgress: { patient: { firstName: "Margaret" }, plan: withStatus(1) },
  notStarted: { patient: { firstName: "Margaret" }, plan: withStatus(0) },
  allDone: { patient: { firstName: "Margaret" }, plan: withStatus(3) },
  restDay: { patient: { firstName: "Margaret" }, plan: [] },
  someLocked: { patient: { firstName: "Margaret" }, plan: withLocked(["sit_to_stand"]) },
  newPatient: { patient: { firstName: "Margaret" }, plan: withLocked(baseItems.map((item) => item.exerciseId)) },
  // Sets: two sets of arm raises with a short rest, and side leg raises on the left only.
  withSets: {
    patient: { firstName: "Margaret" },
    plan: [
      { ...baseItems[0], sets: 2, restSeconds: 5, status: "next" },
      { ...baseItems[2], side: "left", status: "later" },
    ],
  },
  // Days of the week: arm raises only on another day (so not listed today), and a note that the plan
  // changed today (GET /api/today's planChange).
  planChanged: {
    patient: { firstName: "Margaret" },
    plan: [
      { ...baseItems[0], daysOfWeek: [otherDay()], status: "later" },
      { ...baseItems[1], status: "next" },
      { ...baseItems[2], status: "later" },
    ],
    planChange: {
      id: 7,
      startDate: localDate(),
      changedAt: new Date().toISOString(),
      by: { firstName: "Lee" },
      first: false,
    },
  },
  // Paused by the care team (GET /api/today returns no plan and says why).
  paused: {
    patient: { firstName: "Margaret" },
    plan: [],
    programme: {
      status: "paused",
      message: "Your programme is paused. Your care team will let you know when to start again.",
    },
  },
};

// What POST /api/alerts/unwell answers in mock mode (fictional people; 555-01xx is a reserved fictional number).
export const MOCK_UNWELL_ANSWER = {
  alertSent: false,
  careTeam: { clinicianFirstName: "Lee" },
  emergencyContact: {
    name: "Daniel",
    phone: "416-555-0142",
    relationship: "Son",
    email: "daniel@example.com",
    notifyWhenUnwell: false,
  },
};
