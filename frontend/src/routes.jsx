import { lazy } from "react";
import AddClinician from "@/pages/AddClinician.jsx";
import ClinicianInvite from "@/pages/ClinicianInvite.jsx";
import DeleteAccount from "@/pages/DeleteAccount.jsx";
import EmergencyContact from "@/pages/EmergencyContact.jsx";
import Help from "@/pages/Help.jsx";
import Join from "@/pages/Join.jsx";
import MyHistory from "@/pages/MyHistory.jsx";
import NoClinic from "@/pages/NoClinic.jsx";
import Progress from "@/pages/Progress.jsx";
import Settings from "@/pages/Settings.jsx";
import SignIn from "@/pages/SignIn.jsx";
import Today from "@/pages/Today.jsx";
import Welcome from "@/pages/Welcome.jsx";

// Loaded only when first opened, so patients never download the clinician screens, and nobody downloads
// the camera session (and MediaPipe's code) before starting an exercise.
const Session = lazy(() => import("@/pages/Session.jsx"));
const PatientList = lazy(() => import("@/pages/clinician/PatientList.jsx"));
const PatientDetail = lazy(() => import("@/pages/clinician/PatientDetail.jsx"));
const PlanEditor = lazy(() => import("@/pages/clinician/PlanEditor.jsx"));
const RecordBaseline = lazy(() => import("@/pages/clinician/RecordBaseline.jsx"));
const ReferralCodes = lazy(() => import("@/pages/clinician/ReferralCodes.jsx"));
const Team = lazy(() => import("@/pages/clinician/Team.jsx"));

/**
 * Every screen, who may see it, and its title (the browser tab says "<title> · MoveMint"). Someone who may
 * not see a screen is sent to their home screen (App.jsx). The list's order never changes, so a page stays
 * mounted when the sign-in status changes under it (Join keeps what was typed when the account is made).
 *
 * access:
 *   "anyone"                       signed in or not (Help, a clinic's invitation)
 *   "signedIn" | "patient" | "clinician" | "head"   the head of a clinic also manages its team
 *   "join"                         signed out or without a care team yet; or a patient with an emailed invite
 *   ["signedOut", ...]             these sign-in statuses only (AuthContext)
 * redirect: an old address that now lives elsewhere.
 */
export const ROUTES = [
  { path: "/welcome", page: Welcome, title: "Welcome", access: ["signedOut"] },
  { path: "/sign-in", page: SignIn, title: "Sign in", access: ["signedOut"] },
  // No passwords any more: sign-in is an email code. Keep old links working.
  { path: "/forgot-password", redirect: "/sign-in" },
  { path: "/join", page: Join, title: "Join", access: "join" },
  { path: "/clinician-invite", page: ClinicianInvite, title: "Your clinic’s invitation", access: "anyone" },
  { path: "/no-clinic", page: NoClinic, title: "No clinic", access: ["noClinic"] },
  { path: "/help", page: Help, title: "Help", access: "anyone" },
  { path: "/settings", page: Settings, title: "Settings", access: "signedIn" },
  { path: "/settings/contact", page: EmergencyContact, title: "Emergency contact", access: "patient" },
  { path: "/settings/history", page: MyHistory, title: "Who has seen your information", access: "patient" },
  { path: "/settings/delete", page: DeleteAccount, title: "Delete your account", access: "patient" },
  { path: "/settings/add-clinician", page: AddClinician, title: "Add your clinician", access: "patient" },
  // These lived under Help before Settings existed; keep old links working.
  { path: "/help/contact", redirect: "/settings/contact" },
  { path: "/help/history", redirect: "/settings/history" },
  { path: "/help/delete", redirect: "/settings/delete" },
  { path: "/", page: Today, title: "Today", access: "patient" },
  { path: "/progress", page: Progress, title: "My progress", access: "patient" },
  { path: "/session/:exerciseId", page: Session, title: "Exercise", access: "patient" },
  { path: "/clinician/patients", page: PatientList, title: "Patients", access: "clinician" },
  { path: "/clinician/patients/:patientId", page: PatientDetail, title: "Patient", access: "clinician" },
  { path: "/clinician/patients/:patientId/plan", page: PlanEditor, title: "Edit plan", access: "clinician" },
  {
    path: "/clinician/patients/:patientId/baseline/:exerciseId",
    page: RecordBaseline,
    title: "Record in clinic",
    access: "clinician",
  },
  { path: "/clinician/codes", page: ReferralCodes, title: "Referral codes", access: "clinician" },
  { path: "/clinician/team", page: Team, title: "Team", access: "head" },
];

/**
 * May this person see a screen with this access rule?
 * who: { status, patient, clinician, head, invite } (invite: an emailed invite is waiting)
 */
export function mayView(access, who) {
  if (Array.isArray(access)) return access.includes(who.status);
  switch (access) {
    case "anyone":
      return true;
    case "signedIn":
      return who.patient || who.clinician;
    case "patient":
      return who.patient;
    case "clinician":
      return who.clinician;
    case "head":
      return who.head;
    case "join":
      // Signed-in patients come here only with an emailed invite: joining another clinician.
      return (who.patient && who.invite) || who.status === "signedOut" || who.status === "needsCode";
    default:
      throw new Error(`Unknown access rule ${access}`);
  }
}

export const APP_NAME = "MoveMint";
