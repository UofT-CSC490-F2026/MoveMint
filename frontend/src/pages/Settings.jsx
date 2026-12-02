import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext.jsx";
import { AlertEmailSection } from "@/components/settings/AlertEmailSection.jsx";
import { BirthYearSection } from "@/components/settings/BirthYearSection.jsx";
import { EmailSection } from "@/components/settings/EmailSection.jsx";
import { NameSection } from "@/components/settings/NameSection.jsx";
import Button from "@/components/ui/Button.jsx";
import DisplaySettings from "@/components/settings/DisplaySettings.jsx";
import EmergencyContactSection from "@/components/settings/EmergencyContactSection.jsx";
import SignOutConfirm from "@/components/settings/SignOutConfirm.jsx";
import ReminderSettings from "@/components/settings/ReminderSettings.jsx";
import { Notice } from "@/components/ui/TextField.jsx";
import { CONTACT_SAVED } from "@/pages/EmergencyContact.jsx";
import { BACK_TO_TODAY } from "@/copy/common.js";
import PageTitle from "@/components/ui/PageTitle.jsx";
import { Contents, Group, goTo } from "@/components/settings/Group.jsx";
import { ClinicianSettings } from "@/components/settings/ClinicianSettings.jsx";
import { TimeZoneSection } from "@/components/settings/TimeZoneSection.jsx";
import { CareTeamSection } from "@/components/settings/CareTeamSection.jsx";
import { YourInformation } from "@/components/settings/YourInformation.jsx";
import { TrainingConsentSection } from "@/components/settings/TrainingConsentSection.jsx";

/**
 * Settings for the signed-in person, in groups with a list of them at the top ("On this page").
 * Patients: how MoveMint looks (text size first, so the rest is readable), about them (name, year of birth,
 * email), safety (emergency contact), their exercises (reminder, time zone), care team, privacy, sign out. Clinicians: alerts (alert
 * email, time zone), about them (name, email), how MoveMint looks, sign out. There are no passwords:
 * everyone signs in with a code sent to their email. Help stays for help: what to do if unwell, and who to call.
 * Clinicians get their own layout (ClinicianSettings), sized like their other screens; the patient one is unchanged.
 */
export default function Settings() {
  const { user, signOut } = useAuth();
  const { hash, state } = useLocation();

  // A link to one part (e.g. /settings#birth-year from Today, #safety after saving the contact) scrolls to it
  // once it's there.
  useEffect(() => {
    if (!hash) return undefined;
    const timer = setTimeout(() => goTo(hash.slice(1)), 400);
    return () => clearTimeout(timer);
  }, [hash]);
  const patient = user.role === "patient";
  const [confirmingSignOut, setConfirmingSignOut] = useState(false);

  const signOutGroup = {
    id: "sign-out",
    title: "Sign out",
    body: (
      <>
        <p className="text-lead text-ink-soft">
          You are signed in as {user.firstName}. On a shared computer, sign out when you are done.
        </p>
        <Button variant="secondary" className="self-start" onClick={() => setConfirmingSignOut(true)}>
          Sign out
        </Button>
        {confirmingSignOut && (
          <SignOutConfirm
            audience={patient ? "patient" : "clinician"}
            onCancel={() => setConfirmingSignOut(false)}
            onConfirm={() => signOut()}
          />
        )}
      </>
    ),
  };
  // Patients, in the order people tend to look: make it easy to read first, then who they are, who to call if
  // something happens, their daily exercises, the people who can see their information, then privacy and leaving.
  const groups = patient
    ? [
        { id: "display", title: "How MoveMint looks", body: <DisplaySettings camera /> },
        {
          id: "about-you",
          title: "About you",
          body: (
            <>
              <NameSection />
              <BirthYearSection />
              <EmailSection />
            </>
          ),
        },
        {
          id: "safety",
          title: "Safety",
          body: (
            <>
              <Notice>{CONTACT_SAVED[state?.saved]}</Notice>
              <EmergencyContactSection />
            </>
          ),
        },
        {
          id: "exercises",
          title: "Your exercises",
          body: (
            <>
              <ReminderSettings />
              <TimeZoneSection />
            </>
          ),
        },
        { id: "care-team", title: "Your care team", body: <CareTeamSection /> },
        {
          id: "privacy",
          title: "Privacy",
          body: (
            <>
              <YourInformation />
              {/* Free accounts are asked at sign-up, so they can change it here. Joining with a code doesn't ask. */}
              {user.tier === "free" && <TrainingConsentSection />}
            </>
          ),
        },
        signOutGroup,
      ]
    : [
        {
          id: "alerts",
          title: "Alerts",
          body: (
            <>
              <AlertEmailSection />
              <TimeZoneSection clinician />
            </>
          ),
        },
        {
          id: "about-you",
          title: "About you",
          body: (
            <>
              <NameSection />
              <EmailSection />
            </>
          ),
        },
        { id: "display", title: "How MoveMint looks", body: <DisplaySettings /> },
        signOutGroup,
      ];

  if (!patient) return <ClinicianSettings groups={groups} />;

  return (
    <section className="flex flex-col gap-8">
      <PageTitle id="group-top" tabIndex={-1} className="scroll-mt-6">
        Settings
      </PageTitle>

      {/* Wide screens: the list sits beside the settings and stays in view. Narrower: it's at the top. */}
      <div className="flex flex-col gap-14 lg:grid lg:grid-cols-[17rem_minmax(0,48rem)] lg:items-start lg:gap-12">
        <Contents groups={groups} />
        <div className="flex flex-col gap-14">
          {groups.map(({ id, title, body }) => (
            <Group key={id} id={id} title={title}>
              {body}
            </Group>
          ))}

          <Button to="/" variant="secondary" className="self-start">
            {BACK_TO_TODAY}
          </Button>
        </div>
      </div>
    </section>
  );
}
