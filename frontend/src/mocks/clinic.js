// The fictional demo clinic for mock mode. None are real people. Shapes match GET /api/clinic,
// /api/clinic/members, /api/clinic/invites and /api/patients/{id}/care-team.
//
// Lee (lee@example.com) is the clinic's head and every mock patient's main clinician. Sam and Priya are
// clinicians. Jordan has an open invitation: create an account as jordan@example.com (any 6 digits for
// the email code) to see the accept screen.

const daysAgo = (n) => new Date(Date.now() - n * 86400000).toISOString();
const daysAhead = (n) => new Date(Date.now() + n * 86400000).toISOString();

export const MOCK_CLINIC = { id: "00000000-0000-4000-8000-0000000000c1", name: "Maple Street Physio (demo)" };

export const LEE_ID = "00000000-0000-4000-8000-000000000002";
export const PRIYA_ID = "00000000-0000-4000-8000-000000000003";
export const SAM_ID = "00000000-0000-4000-8000-000000000004";

export function mockTeam() {
  return {
    members: [
      { id: LEE_ID, firstName: "Lee", role: "head", joinedAt: daysAgo(400) },
      { id: PRIYA_ID, firstName: "Priya", role: "clinician", joinedAt: daysAgo(200) },
      { id: SAM_ID, firstName: "Sam", role: "clinician", joinedAt: daysAgo(90) },
    ],
    invites: [
      {
        id: "00000000-0000-4000-8000-0000000000e1",
        firstName: "Jordan",
        role: "clinician",
        status: "open",
        email: "jordan@example.com",
        invitedBy: { id: LEE_ID, firstName: "Lee" },
        createdAt: daysAgo(2),
        expiresAt: daysAhead(5),
        sentAt: daysAgo(2),
        sends: 1,
        delivery: "sent",
      },
    ],
  };
}
