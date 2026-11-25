// Fictional demo data. "Margaret" is not a real patient.
// The backend has no users, plans or adherence yet, so the Today screen is fully mocked.

const baseItems = [
  { exerciseId: "calf_raise", target: { reps: 10 }, minutes: 2 },
  { exerciseId: "sit_to_stand", target: { reps: 10 }, minutes: 3 },
  { exerciseId: "one_leg_stand", target: { seconds: 10 }, minutes: 2 },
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
  // Paused by the care team (GET /api/today returns no plan and says why).
  paused: { patient: { firstName: "Margaret" }, plan: [],
    programme: { status: "paused", message: "Your programme is paused. Your care team will let you know when to start again." } },
};

// What POST /api/alerts/unwell answers in mock mode (fictional people; 555-01xx is a reserved fictional number).
export const MOCK_UNWELL_ANSWER = {
  alertSent: false,
  careTeam: { clinicianFirstName: "Lee" },
  emergencyContact: { name: "Daniel", phone: "416-555-0142", relationship: "Son", textWhenUnwell: false },
};
