import { Link, useLocation } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext.jsx";
import { backLabel, backTo } from "@/lib/helpBack.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

/**
 * Help for clinicians: their job in MoveMint, in the order it happens. Help.jsx hands clinicians here, so the
 * patient Help page is untouched. Styled like the other clinician pages (full width, cards, base text).
 * An unwell report comes first because it's the one thing that can't wait.
 */
export default function ClinicianHelp() {
  const auth = useAuth();
  const from = useLocation().state?.from;
  const head = auth.user.clinic?.myRole === "head";
  return (
    <div className="flex flex-col gap-6 text-base">
      <header>
        <PageTitle audience="clinician">Help</PageTitle>
        <p className="mt-1 max-w-3xl text-ink-soft">
          How your part of MoveMint works, from adding a patient to following up when they don’t feel well.
        </p>
      </header>

      <section
        aria-labelledby="unwell-heading"
        className="flex flex-col gap-3 rounded-xl border-2 border-vermilion bg-white/70 p-5"
      >
        <h2 id="unwell-heading" className="text-lg font-bold text-vermilion">
          When a patient reports feeling unwell
        </h2>
        <p className="max-w-4xl">
          When a patient taps “I feel unwell”, MoveMint emails your alert address and the patient shows at the top of
          Your Patients as <strong>Reported feeling unwell</strong>.
        </p>
        <ul className={LIST}>
          <li>
            Open the patient to see what they reported, which exercise they were doing, and who else was told (such as
            their emergency contact).
          </li>
          <li>
            Follow up with them in the usual way, then press <strong>Acknowledge</strong> on the report. The flag clears
            once every report is acknowledged.
          </li>
          <li>
            To stop their exercises while you follow up, pause their programme. “I feel unwell” still works while
            paused.
          </li>
        </ul>
        <p className="font-bold">
          MoveMint is not watched around the clock. Patients are told to call 911 for chest pain, trouble breathing,
          fainting or a fall where they are hurt.
        </p>
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <Topic id="add" title="1. Add a patient" link={{ to: "/clinician/codes", label: "Go to Referral codes" }}>
          <p>
            On <strong>Referral codes</strong>, make a code and print or copy it for the patient, or invite them by
            email. Each code works once. Once they sign up, they appear on Your Patients.
          </p>
        </Topic>

        <Topic id="plan" title="2. Set their plan">
          <p>
            On the patient’s page, choose <strong>Change plan</strong> to pick their exercises, sets, reps or hold
            times, and rest days. Every change is kept in the plan history.
          </p>
        </Topic>

        <Topic id="introduce" title="3. Introduce each exercise in clinic">
          <p>
            Each exercise stays <strong>locked at home</strong> until you’ve done it with the patient in clinic. Only
            unlock an exercise once they can do it safely on their own.
          </p>
          <ul className={LIST}>
            <li>
              <strong>Camera exercises</strong> (like sit-to-stand): choose <strong>Practise with camera</strong> and
              practise together on your computer. The patient does 3 careful reps in front of the camera, you check each
              one, and you approve the exercise for home once they’ve done it safely. If the camera couldn’t see 3 reps
              clearly, try again.
            </li>
            <li>
              <strong>Other exercises</strong>: choose <strong>Mark as done together</strong>.
            </li>
          </ul>
        </Topic>

        <Topic
          id="follow"
          title="4. Check who needs follow-up"
          link={{ to: "/clinician/patients", label: "Go to Your Patients" }}
        >
          <p>Your Patients puts the people who need you first. A patient is flagged when they:</p>
          <ul className={LIST}>
            <li>reported feeling unwell and the report isn’t acknowledged yet</li>
            <li>need their first session in clinic (an exercise in today’s plan is still locked)</li>
            <li>have a plan but haven’t exercised in 7 days</li>
            <li>did under half their planned exercises in the last 7 days</li>
            <li>have nothing planned today</li>
          </ul>
          <p>
            Patients who joined in the last 30 days are marked <strong>New</strong>. Their exercise-amount flags start
            after their first month. To nudge several patients at once, select them and send a reminder.
          </p>
        </Topic>

        <Topic id="sessions" title="5. Read their sessions">
          <ul className={LIST}>
            <li>
              Counts are what the patient saved in the app. A day with nothing saved shows as none done. Missing days
              are never filled in.
            </li>
            <li>
              For camera exercises, each session shows the reps counted live, what the patient was told, and the{" "}
              <strong>reps not counted</strong> with the reason (for example, didn’t stand fully or sat down too fast).
            </li>
            <li>Add notes to the patient’s page to keep a record for yourself and other clinicians.</li>
          </ul>
        </Topic>

        <Topic id="programme" title="6. Change their programme">
          <ul className={LIST}>
            <li>
              <strong>Pause</strong>: no exercises or reminders until you resume.
            </li>
            <li>
              <strong>Discharge</strong>: when they finish the programme. You can resume it later if needed.
            </li>
            <li>
              <strong>Move to another clinician</strong>: hands their care over. You will no longer see them.
            </li>
          </ul>
        </Topic>

        {head ? (
          <HeadTopics />
        ) : (
          <Topic id="team-heading" title="Working with your clinic">
            <p>
              A head of your clinic adds new clinicians and chooses who is on each patient’s care team. To see a patient
              you aren’t looking after yet, or to bring a colleague into the clinic, ask a head.
            </p>
          </Topic>
        )}

        <Topic id="privacy" title="Privacy">
          <p>
            Every time anyone views or changes a patient’s information, it’s recorded in that patient’s access history,
            and the patient can see who looked. Only open a record when you’re involved in their care.
          </p>
        </Topic>

        <Topic id="settings-heading" title="Looking for settings?" link={{ to: "/settings", label: "Go to Settings" }}>
          <p className="text-ink-soft">
            Your alert email, the time zone for alert emails, the email you sign in with, text size and signing out are
            in Settings.
          </p>
        </Topic>
      </div>

      <Link to={backTo(from, "/clinician/patients")} className="self-start font-bold text-mint">
        {backLabel(from, "Back to Patients")}
      </Link>
    </div>
  );
}

const LIST = "flex list-disc flex-col gap-1 pl-6";

/** Only heads run the Team page, so only they see how to add staff and set care teams. */
function HeadTopics() {
  return (
    <>
      <Topic
        id="add-staff"
        title="For heads: add a clinician or staff member"
        link={{ to: "/clinician/team", label: "Go to Team" }}
      >
        <ol className="flex list-decimal flex-col gap-1 pl-6">
          <li>
            On <strong>Team</strong>, under <strong>Invitations</strong>, enter their first name and work email.
          </li>
          <li>
            Choose their role. A <strong>Clinician</strong> sees only the patients on their care teams. A{" "}
            <strong>Head</strong> sees everyone in the clinic and can manage the team too.
          </li>
          <li>
            Press <strong>Send invitation</strong>. They get an email with a link to sign in.
          </li>
          <li>
            They sign in with the same email you invited. Once they do, they appear under <strong>Members</strong>.
          </li>
        </ol>
        <ul className={LIST}>
          <li>
            An invitation works for 7 days. Until then you can <strong>Resend</strong> or <strong>Cancel</strong> it
            from the Invitations list.
          </li>
          <li>
            Use their work email. An email that already has a MoveMint account (as a patient or a clinician) can’t
            accept.
          </li>
          <li>
            A new clinician starts with no patients. Add them to care teams, or they can invite their own patients.
          </li>
        </ul>
      </Topic>

      <Topic id="manage-team" title="For heads: care teams, roles and leaving staff">
        <ul className={LIST}>
          <li>
            <strong>Care team</strong>: on a patient’s page, add a clinician with <strong>full</strong> access (can
            change the plan and acknowledge unwell reports) or <strong>view only</strong> (can read and add notes). Each
            patient has one <strong>main clinician</strong>, who gets their unwell alerts.
          </li>
          <li>
            <strong>Make head</strong> or <strong>Make clinician</strong> on Team changes someone’s role. A clinic
            always keeps at least one head.
          </li>
          <li>
            <strong>Remove</strong> someone who leaves. First you choose a new main clinician for each of their
            patients. Their notes and approvals keep their name.
          </li>
        </ul>
      </Topic>
    </>
  );
}

/** One card of the guide: a heading, its points, and optionally a link to the page it's about. */
function Topic({ id, title, link, children }) {
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3 rounded-xl border border-ink/15 bg-white/70 p-5">
      <h2 id={id} className="text-lg font-bold">
        {title}
      </h2>
      {children}
      {link && (
        <Link
          to={link.to}
          className="mt-auto inline-flex min-h-11 items-center self-start rounded-control border-2 border-ink bg-ground px-4 font-bold text-ink no-underline hover:bg-ground-deep"
        >
          {link.label}
        </Link>
      )}
    </section>
  );
}
