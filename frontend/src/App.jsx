import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext.jsx";
import IdleTimeout from "@/auth/IdleTimeout.jsx";
import AppShell from "@/components/layout/AppShell.jsx";
import Button from "@/components/ui/Button.jsx";
import ErrorBoundary from "@/components/layout/ErrorBoundary.jsx";
import ClinicianInvite from "@/pages/ClinicianInvite.jsx";
import EmergencyContact from "@/pages/EmergencyContact.jsx";
import Help from "@/pages/Help.jsx";
import MyHistory from "@/pages/MyHistory.jsx";
import NoClinic from "@/pages/NoClinic.jsx";
import DeleteAccount from "@/pages/DeleteAccount.jsx";
import Join from "@/pages/Join.jsx";
import Progress from "@/pages/Progress.jsx";
import Session from "@/pages/Session.jsx";
import SignIn from "@/pages/SignIn.jsx";
import Today from "@/pages/Today.jsx";
import Welcome from "@/pages/Welcome.jsx";
import { hasInvite } from "@/lib/invite.js";
import PatientDetail from "@/pages/clinician/PatientDetail.jsx";
import PatientList from "@/pages/clinician/PatientList.jsx";
import PlanEditor from "@/pages/clinician/PlanEditor.jsx";
import RecordBaseline from "@/pages/clinician/RecordBaseline.jsx";
import ReferralCodes from "@/pages/clinician/ReferralCodes.jsx";
import Team from "@/pages/clinician/Team.jsx";
import Settings from "@/pages/Settings.jsx";
import { OFFLINE_TITLE } from "@/copy/common.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

/**
 * Every route is always listed in the same order, and each one decides from the sign-in status
 * whether to show its page or send the person where they belong. Keeping the list fixed means a page
 * stays mounted when the status changes under it (Join keeps what was typed when the account is made).
 * Help is open to everyone. Settings is for anyone signed in (patients and clinicians see different sections).
 * A clinic's invitation lands on /clinician-invite, whatever the status (the page decides what to show).
 */
export default function App() {
  const auth = useAuth();
  const { pathname } = useLocation();
  const { status, user } = auth;
  const patient = status === "signedIn" && user.role === "patient";
  const clinician = status === "signedIn" && user.role === "clinician";
  const head = clinician && user.clinic?.myRole === "head";
  const home = { signedOut: "/welcome", needsCode: "/join", needsInviteAccept: "/clinician-invite", noClinic: "/no-clinic",
    signedIn: clinician ? "/clinician/patients" : "/" }[status];

  const only = (allowed, element) => (allowed.includes(status) ? element : <Navigate to={home} replace />);
  const patientOnly = (element) => (patient ? element : <Navigate to={home} replace />);
  const clinicianOnly = (element) => (clinician ? element : <Navigate to={home} replace />);

  if (status === "loading" || status === "offline") {
    return (
      <AppShell nav={false}>
        {status === "loading" ? (
          <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
            Opening MoveMint…
          </p>
        ) : (
          <section role="alert" className="max-w-2xl">
            <PageTitle>{OFFLINE_TITLE}</PageTitle>
            <p className="mt-3 text-lead text-ink-soft">Check that your internet is on, then try again.</p>
            <Button size="hero" className="mt-8" onClick={() => auth.retry()}>
              Try again
            </Button>
          </section>
        )}
      </AppShell>
    );
  }

  return (
    <AppShell nav={patient ? "patient" : head ? "head" : clinician ? "clinician" : false}>
      <ErrorBoundary resetKey={pathname} home={home}>
      <Routes>
        <Route path="/welcome" element={only(["signedOut"], <Welcome />)} />
        <Route path="/sign-in" element={only(["signedOut"], <SignIn />)} />
        {/* No passwords any more: sign-in is an email code. Keep old links working. */}
        <Route path="/forgot-password" element={<Navigate to="/sign-in" replace />} />
        {/* Signed-in patients come here only with an emailed invite: joining another clinician. */}
        <Route path="/join" element={patient && hasInvite() ? <Join /> : only(["signedOut", "needsCode"], <Join />)} />
        <Route path="/clinician-invite" element={<ClinicianInvite />} />
        <Route path="/no-clinic" element={only(["noClinic"], <NoClinic />)} />
        <Route path="/help" element={<Help />} />
        <Route path="/settings" element={patient || clinician ? <Settings /> : <Navigate to={home} replace />} />
        <Route path="/settings/contact" element={patientOnly(<EmergencyContact />)} />
        <Route path="/settings/history" element={patientOnly(<MyHistory />)} />
        <Route path="/settings/delete" element={patientOnly(<DeleteAccount />)} />
        {/* These lived under Help before Settings existed; keep old links working. */}
        <Route path="/help/contact" element={<Navigate to="/settings/contact" replace />} />
        <Route path="/help/history" element={<Navigate to="/settings/history" replace />} />
        <Route path="/help/delete" element={<Navigate to="/settings/delete" replace />} />
        <Route path="/" element={patientOnly(<Today />)} />
        <Route path="/progress" element={patientOnly(<Progress />)} />
        <Route path="/session/:exerciseId" element={patientOnly(<Session />)} />
        <Route path="/clinician/patients" element={clinicianOnly(<PatientList />)} />
        <Route path="/clinician/patients/:patientId" element={clinicianOnly(<PatientDetail />)} />
        <Route path="/clinician/patients/:patientId/plan" element={clinicianOnly(<PlanEditor />)} />
        <Route path="/clinician/patients/:patientId/baseline/:exerciseId" element={clinicianOnly(<RecordBaseline />)} />
        <Route path="/clinician/codes" element={clinicianOnly(<ReferralCodes />)} />
        <Route path="/clinician/team" element={head ? <Team /> : <Navigate to={home} replace />} />
        <Route path="*" element={<Navigate to={home} replace />} />
      </Routes>
      </ErrorBoundary>
      {status === "signedIn" && <IdleTimeout />}
    </AppShell>
  );
}
