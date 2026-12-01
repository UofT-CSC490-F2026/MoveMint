// Fictional 4 weeks for mock mode, same shape as GET /api/me/progress. Built from today's date so the
// page always looks current; the pattern is fixed (no randomness) so screenshots and tests repeat.
const PATTERN = [3, 3, 2, 0, 3, 1, 3, 3, 3, 0, 2, 3, 3, 3, 1, 3, 3, 0, 3, 2, 3, 3, 3, 2, 0, 3, 3, 1];

const iso = (date) => date.toISOString().slice(0, 10);

export function mockProgress(days = 28, now = new Date()) {
  const today = new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()));
  const rows = Array.from({ length: days }, (_, index) => {
    const day = new Date(today);
    day.setUTCDate(today.getUTCDate() - (days - 1 - index));
    const done = PATTERN[(PATTERN.length - days + index + PATTERN.length * 10) % PATTERN.length];
    return { date: iso(day), planned: 3, done, extra: 0, unwell: index === days - 9 ? 1 : 0 };
  });
  const started = new Date(today);
  started.setUTCDate(today.getUTCDate() - 70); // their first results, about 10 weeks ago
  const planned = rows.reduce((sum, row) => sum + row.planned, 0);
  const done = rows.reduce((sum, row) => sum + row.done, 0);
  return {
    from: rows[0].date,
    to: rows.at(-1).date,
    timezone: "America/Toronto",
    days: rows,
    totals: {
      planned,
      done,
      adherence: Math.round((done / planned) * 1000) / 1000,
      activeDays: rows.filter((row) => row.done > 0).length,
      unwellReports: rows.reduce((sum, row) => sum + row.unwell, 0),
    },
    byExercise: [
      {
        exerciseId: "arm_abduction",
        times: 21,
        totalReps: 420,
        totalSeconds: 0,
        lastDoneAt: now.toISOString(),
        feelings: { easy: 9, just_right: 10, hard: 2 },
        firstBest: { value: 6, unit: "reps", at: started.toISOString() },
        latestBest: { value: 12, unit: "reps", at: now.toISOString() },
      },
      {
        exerciseId: "side_leg_raise",
        times: 17,
        totalReps: 300,
        totalSeconds: 0,
        lastDoneAt: now.toISOString(),
        feelings: { easy: 3, just_right: 9, hard: 5 },
        firstBest: { value: 5, unit: "reps", at: started.toISOString() },
        latestBest: { value: 10, unit: "reps", at: now.toISOString() },
      },
      {
        exerciseId: "sit_to_stand",
        times: 20,
        totalReps: 196,
        totalSeconds: 0,
        lastDoneAt: now.toISOString(),
        feelings: { easy: 6, just_right: 11, hard: 3 },
        firstBest: { value: 8, unit: "reps", at: started.toISOString() },
        latestBest: { value: 12, unit: "reps", at: now.toISOString() },
      },
    ],
    lastActivityAt: now.toISOString(),
  };
}
