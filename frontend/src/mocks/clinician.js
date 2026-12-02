// Fictional patients and referral codes for the clinician screens in mock mode. None are real people.
// Shapes match GET /api/patients, GET /api/patients/{id} and the referral-code endpoints.
import { mockProgress } from "@/mocks/progress.js";
import { EXERCISES } from "@/data/exercises.js";

const iso = (date) => date.toISOString();
const daysAgo = (n, hour = 15) => {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() - n);
  d.setUTCHours(hour, 0, 0, 0);
  return d;
};
const today = () => new Date().toISOString().slice(0, 10);

export const MOCK_PATIENTS = [
  {
    id: "00000000-0000-4000-8000-000000000011",
    firstName: "Margaret",
    reasons: ["unwell"],
    unacknowledgedUnwell: 1,
    lastActivityAt: iso(daysAgo(0)),
    lastUnwellAt: iso(daysAgo(1, 14)),
    last7Days: { planned: 21, done: 17, adherence: 0.81, activeDays: 6, unwellReports: 1 },
    joinedAt: iso(daysAgo(40)),
    timezone: "America/Toronto",
  },
  {
    id: "00000000-0000-4000-8000-000000000016",
    firstName: "Ruth",
    unacknowledgedUnwell: 0,
    reasons: ["needs_baseline", "new"],
    lastActivityAt: null,
    lastUnwellAt: null,
    last7Days: { planned: 0, done: 0, adherence: null, activeDays: 0, unwellReports: 0 },
    joinedAt: iso(daysAgo(0, 14)),
    timezone: "America/Toronto",
    exercisesNeedingBaseline: 3,
  },
  {
    id: "00000000-0000-4000-8000-000000000012",
    firstName: "Harold",
    unacknowledgedUnwell: 0,
    reasons: ["no_activity"],
    lastActivityAt: iso(daysAgo(11)),
    lastUnwellAt: null,
    last7Days: { planned: 21, done: 0, adherence: 0, activeDays: 0, unwellReports: 0 },
    joinedAt: iso(daysAgo(30)),
    timezone: "America/Toronto",
  },
  {
    id: "00000000-0000-4000-8000-000000000013",
    firstName: "Priya",
    unacknowledgedUnwell: 0,
    reasons: ["low_adherence"],
    lastActivityAt: iso(daysAgo(2)),
    lastUnwellAt: null,
    last7Days: { planned: 14, done: 5, adherence: 0.357, activeDays: 2, unwellReports: 0 },
    joinedAt: iso(daysAgo(45)),
    timezone: "America/Toronto",
  },
  {
    id: "00000000-0000-4000-8000-000000000014",
    firstName: "Walter",
    unacknowledgedUnwell: 0,
    reasons: ["no_plan", "new"],
    lastActivityAt: null,
    lastUnwellAt: null,
    last7Days: { planned: 0, done: 0, adherence: null, activeDays: 0, unwellReports: 0 },
    joinedAt: iso(daysAgo(1)),
    timezone: "America/Toronto",
  },
  {
    id: "00000000-0000-4000-8000-000000000015",
    firstName: "Joan",
    unacknowledgedUnwell: 0,
    reasons: [],
    lastActivityAt: iso(daysAgo(0, 13)),
    lastUnwellAt: null,
    last7Days: { planned: 21, done: 21, adherence: 1, activeDays: 7, unwellReports: 0 },
    joinedAt: iso(daysAgo(60)),
    timezone: "America/Toronto",
  },
];

// With each prescription, like the backend's plan items (see lib/prescription.js).
const PRESCRIPTION = { sets: 1, side: null, position: null, load: null, restSeconds: null, daysOfWeek: null };
const PLAN = [
  { exerciseId: "arm_abduction", target: { reps: 10 }, minutes: 2, ...PRESCRIPTION, position: "seated" },
  { exerciseId: "sit_to_stand", target: { reps: 10 }, minutes: 3, ...PRESCRIPTION },
  {
    exerciseId: "side_leg_raise",
    target: { reps: 10 },
    minutes: 2,
    ...PRESCRIPTION,
    position: "standing_with_support",
  },
];

// Which exercises each mock patient has been introduced to: everyone but Ruth (who just joined) already
// did theirs before baselines existed. Shapes match GET /api/patients/{id}/baselines.
// Exercises the camera can count, from the registry (exercises/*.json with camera set).
export const CAMERA_EXERCISES = Object.values(EXERCISES)
  .filter((e) => e.camera)
  .map((e) => e.id);
export const BASELINE_REPS = 3;

export function mockStartingBaselines(id) {
  const row = MOCK_PATIENTS.find((p) => p.id === id);
  if (!row || row.firstName === "Ruth") return {};
  return Object.fromEntries(
    PLAN.map(({ exerciseId }, index) => [
      exerciseId,
      {
        id: index + 1,
        exerciseId,
        method: "carried_over",
        sessionId: null,
        usableReps: null,
        note: "Already doing this exercise before baselines",
        approvedAt: row.joinedAt,
        approvedBy: null,
        replacedAt: null,
      },
    ]),
  );
}

export const BIRTH_YEARS = { Margaret: 1948, Ruth: 1951, Joan: 1944 };

// How each mock patient set up their daily reminder (Ruth and Walter haven't), and who has already done
// everything today (Joan), for bulk reminders. Shapes match POST /api/reminders/bulk(/preview).
export const MOCK_REMINDERS = { Margaret: "email", Harold: "email", Priya: "email", Joan: "email" }; // texts are off
export const MOCK_ALL_DONE_TODAY = ["Joan"];

export function mockPatientDetail(id, days = 28) {
  const row = MOCK_PATIENTS.find((p) => p.id === id);
  if (!row) return null;
  const planned = row.reasons.includes("no_plan") ? [] : PLAN;
  return {
    patient: {
      id: row.id,
      firstName: row.firstName,
      timezone: row.timezone,
      joinedAt: row.joinedAt,
      // Year of birth from sign-up (made up); age is this year minus it, as the backend works it out.
      birthYear: BIRTH_YEARS[row.firstName] ?? null,
      age: BIRTH_YEARS[row.firstName] ? new Date().getFullYear() - BIRTH_YEARS[row.firstName] : null,
    },
    reasons: row.reasons,
    unacknowledgedUnwell: row.unacknowledgedUnwell,
    emergencyContact:
      row.firstName === "Margaret"
        ? {
            name: "Daniel",
            phone: "416-555-0142",
            relationship: "Son",
            email: "daniel@example.com",
            notifyWhenUnwell: true,
          }
        : null,
    plan: {
      today: today(),
      current: planned.map((item, order) => ({
        id: order + 1,
        ...item,
        order,
        startDate: row.joinedAt.slice(0, 10),
        endDate: null,
      })),
      upcoming: [],
    },
    progress: mockProgress(days),
    recentResults: row.lastActivityAt
      ? [
          {
            id: 4,
            exerciseId: "sit_to_stand",
            kind: "reps",
            mode: "live",
            target: { reps: 10 },
            sides: [{ side: null, reps: 4, seconds: 0 }],
            stoppedEarly: true,
            feeling: "hard",
            startedAt: row.lastActivityAt,
            endedAt: row.lastActivityAt,
            savedAt: row.lastActivityAt,
            sessionId: "mock-rec-1",
            recordingId: "mock-rec-1",
            planItemId: 2,
            liveSummary: {
              version: 1,
              recordingId: "mock-rec-1",
              calibrationMs: 3000,
              liveReps: 4,
              reps: [
                { rep: 1, atMs: 5600, durationMs: 2600 },
                { rep: 2, atMs: 8500, durationMs: 2900 },
                { rep: 3, atMs: 14900, durationMs: 6400 },
                { rep: 4, atMs: 18300, durationMs: 3400 },
              ],
              feedback: [
                { atMs: 3000, text: "Now begin", tone: "good" },
                { atMs: 5600, text: "1", tone: "good" },
                { atMs: 8500, text: "2", tone: "good" },
                { atMs: 10200, text: "I can’t see you. Step back into view.", tone: "adjust" },
                { atMs: 12800, text: "I can see you again", tone: "good" },
                { atMs: 14900, text: "3", tone: "good" },
                { atMs: 18300, text: "4", tone: "good" },
              ],
              incomplete: [
                { repIndex: 2, atMs: 21400, cue: "Try standing a little taller.", issue: "extension" },
                { repIndex: 3, atMs: 24800, cue: "Stand up a little straighter.", issue: "extension" },
              ],
            },
          },
          {
            id: 3,
            exerciseId: "arm_abduction",
            kind: "reps",
            mode: "manual",
            target: { reps: 10 },
            sides: [
              { side: "left", reps: 10, seconds: 0 },
              { side: "right", reps: 10, seconds: 0 },
            ],
            stoppedEarly: false,
            feeling: "just_right",
            startedAt: row.lastActivityAt,
            endedAt: row.lastActivityAt,
            savedAt: row.lastActivityAt,
            sessionId: null,
            planItemId: 1,
          },
          {
            id: 2,
            exerciseId: "side_leg_raise",
            kind: "reps",
            mode: "manual",
            target: { reps: 10 },
            sides: [
              { side: "left", reps: 10, seconds: 0 },
              { side: "right", reps: 6, seconds: 0 },
            ],
            stoppedEarly: true,
            feeling: "hard",
            startedAt: iso(daysAgo(1, 14)),
            endedAt: iso(daysAgo(1, 14)),
            savedAt: iso(daysAgo(1, 14)),
            sessionId: null,
            planItemId: 3,
          },
        ]
      : [],
    notes:
      row.firstName === "Margaret"
        ? [
            {
              id: 1,
              body: "Started the Otago programme. Goal: walk to the corner store without her cane by spring.",
              createdAt: row.joinedAt,
              author: { id: "00000000-0000-4000-8000-000000000002", firstName: "Lee" },
            },
          ]
        : [],
    planHistory: [],
    unwellReports: row.lastUnwellAt
      ? [
          {
            id: 1,
            reportedAt: row.lastUnwellAt,
            exerciseId: "side_leg_raise",
            planItemId: 3,
            details: { sides: [{ side: "left", reps: 4, seconds: 0 }] },
            acknowledgedAt: null,
            acknowledgedBy: null,
            alerts: [
              { to: "clinician", channel: "email", status: "sent", sentAt: row.lastUnwellAt, error: null },
              { to: "emergency_contact", channel: "email", status: "sent", sentAt: row.lastUnwellAt, error: null },
            ],
          },
        ]
      : [],
  };
}

export const MOCK_CODES_FOR_CLINICIAN = [
  {
    code: "JOIN2026",
    status: "active",
    created_at: iso(daysAgo(1)),
    expires_at: iso(daysAgo(-13)),
    redeemed_at: null,
    patient: null,
    invite: { first_name: "Grace", email: "grace@example.com", delivery: "sent", sent_at: iso(daysAgo(1)), sends: 1 },
  },
  {
    code: "DEMO2026",
    status: "active",
    created_at: iso(daysAgo(3)),
    expires_at: iso(daysAgo(-11)),
    redeemed_at: null,
    patient: null,
  },
  {
    code: "KQ7MTRZ4",
    status: "redeemed",
    created_at: iso(daysAgo(41)),
    expires_at: iso(daysAgo(27)),
    redeemed_at: iso(daysAgo(40)),
    patient: { id: MOCK_PATIENTS[0].id, role: "patient", first_name: "Margaret" },
  },
  {
    code: "PX3WHN9C",
    status: "expired",
    created_at: iso(daysAgo(30)),
    expires_at: iso(daysAgo(16)),
    redeemed_at: null,
    patient: null,
  },
  // An invite that ran out unused: the address is forgotten, the name stays so it can be sent again.
  {
    code: "HT6RWZ2M",
    status: "expired",
    created_at: iso(daysAgo(20)),
    expires_at: iso(daysAgo(6)),
    redeemed_at: null,
    patient: null,
    invite: { first_name: "Walter", email: null, delivery: "sent", sent_at: iso(daysAgo(20)), sends: 1 },
  },
];

/**
 * Made-up weekly trends for the mock patients (GET /api/patients/{id}/exercise-trends): steady gains,
 * a missed week, and nothing at all for Ruth, who just joined.
 */
export function mockExerciseTrends(id, weeks = 12) {
  const row = MOCK_PATIENTS.find((p) => p.id === id);
  if (!row) return null;
  const monday = new Date();
  monday.setHours(12, 0, 0, 0);
  monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
  const weekStart = (index) => {
    const day = new Date(monday);
    day.setDate(day.getDate() - 7 * (weeks - 1 - index));
    return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
  };
  const empty = (index) => ({
    weekStart: weekStart(index),
    sessions: 0,
    sets: 0,
    total: 0,
    perSet: null,
    bestSet: null,
    sides: null,
    loadKg: null,
  });
  const active = row.firstName !== "Ruth" && !row.reasons.includes("no_plan");
  const exercises = PLAN.map(({ exerciseId }, which) => {
    const exercise = EXERCISES[exerciseId];
    const hold = exercise.kind === "hold";
    const perSide = exercise.sides === "each";
    return {
      exerciseId,
      unit: hold ? "seconds" : "reps",
      perSide,
      weeks: Array.from({ length: weeks }, (_, index) => {
        if (!active || index === weeks - 5 || (which === 1 && index < 3)) return empty(index); // a missed week
        const best = 6 + Math.round((index * (hold ? 8 : 6)) / weeks);
        const sessions = 3 + (index % 3 === 0 ? -1 : 0);
        const sides = perSide ? { left: best * sessions, right: (best - 1) * sessions } : null;
        const total = perSide ? sides.left + sides.right : best * sessions;
        const sets = sessions; // one set each time; per side, both sides are in it
        return {
          weekStart: weekStart(index),
          sessions,
          sets,
          total,
          perSet: Math.round((total / sets) * 10) / 10,
          bestSet: best,
          sides,
          loadKg: null,
        };
      }),
    };
  });
  return { from: weekStart(0), to: new Date().toISOString().slice(0, 10), timezone: row.timezone, weeks, exercises };
}
