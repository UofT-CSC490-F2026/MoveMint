import { Link } from "react-router-dom";

/**
 * Help for clinicians: their job in MoveMint, in the order it happens. Help.jsx hands clinicians here, so the
 * patient Help page is untouched. Styled like the other clinician pages (full width, cards, base text).
 * An unwell report comes first because it's the one thing that can't wait.
 */
export default function ClinicianHelp() {
  return (
    <div className="flex flex-col gap-6 text-base">
      <header>
        <h1 className="text-[2rem] font-bold tracking-[-0.01em]">Help</h1>
        <p className="mt-1 max-w-3xl text-ink-soft">
          How your part of MoveMint works, from adding a patient to following up when they don’t feel well.
        </p>
      </header>

      <section aria-labelledby="unwell-heading" className="flex flex-col gap-3 rounded-xl border-2 border-vermilion bg-white/70 p-5">
        <h2 id="unwell-heading" className="text-lg font-bold text-vermilion">
          When a patient reports feeling unwell
        </h2>
        <p className="max-w-4xl">
          When a patient taps “I feel unwell”, MoveMint emails your alert address and the patient shows at the top of
          Your Patients as <strong>Reported feeling unwell</strong>.
        </p>
        <ul className={LIST}>
          <li>Open the patient to see what they reported, which exercise they were doing, and who else was told (such as their emergency contact).</li>
          <li>Follow up with them in the usual way, then press <strong>Acknowledge</strong> on the report. The flag clears once every report is acknowledged.</li>
          <li>To stop their exercises while you follow up, pause their programme. “I feel unwell” still works while paused.</li>
        </ul>
        <p className="font-bold">
          MoveMint is not watched around the clock. Patients are told to call 911 for chest pain, trouble breathing,
          fainting or a fall where they are hurt.
        </p>
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <Topic id="add" title="1. Add a patient" link={{ to: "/clinician/codes", label: "Go to Referral codes" }}>
          <p>
            On <strong>Referral codes</strong>, make a code and print or copy it for the patient, or invite them by email.
            Each code works once. Once they sign up, they appear on Your Patients.
          </p>
        </Topic>

        <Topic id="plan" title="2. Set their plan">
          <p>
            On the patient’s page, choose <strong>Change plan</strong> to pick their exercises, sets, reps or hold times,
            and rest days. Every change is kept in the plan history.
          </p>
        </Topic>

        <Topic id="introduce" title="3. Introduce each exercise in clinic">
          <p>
            Each exercise stays <strong>locked at home</strong> until you’ve done it with the patient in clinic. Only
            unlock an exercise once they can do it safely on their own.
          </p>
          <ul className={LIST}>
            <li>
              <strong>Camera exercises</strong> (like sit-to-stand): record a baseline on your computer. The patient does
              the exercise in front of the camera, you review each rep, and you approve 3 good reps as their baseline. If
              there aren’t 3 usable reps, record again.
            </li>
            <li>
              <strong>Other exercises</strong>: choose <strong>Mark as done together</strong>.
            </li>
          </ul>
        </Topic>

        <Topic id="follow" title="4. Check who needs follow-up" link={{ to: "/clinician/patients", label: "Go to Your Patients" }}>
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
            <li>Counts are what the patient saved in the app. A day with nothing saved shows as none done. Missing days are never filled in.</li>
            <li>For camera exercises, each session shows the reps counted live, what the patient was told, and the <strong>reps not counted</strong> with the reason (for example, didn’t stand fully or sat down too fast).</li>
            <li>Add notes to the patient’s page to keep a record for yourself and other clinicians.</li>
          </ul>
        </Topic>

        <Topic id="programme" title="6. Change their programme">
          <ul className={LIST}>
            <li><strong>Pause</strong>: no exercises or reminders until you resume.</li>
            <li><strong>Discharge</strong>: when they finish the programme. You can resume it later if needed.</li>
            <li><strong>Move to another clinician</strong>: hands their care over. You will no longer see them.</li>
          </ul>
        </Topic>

        <Topic id="privacy" title="Privacy">
          <p>
            Every time anyone views or changes a patient’s information, it’s recorded in that patient’s access history,
            and the patient can see who looked. Only open a record when you’re involved in their care.
          </p>
        </Topic>

        <Topic id="settings-heading" title="Looking for settings?" link={{ to: "/settings", label: "Go to Settings" }}>
          <p className="text-ink-soft">
            Your alert email, the time zone for alert emails, the email you sign in with, text size and signing out are in
            Settings.
          </p>
        </Topic>
      </div>

      <Link to="/clinician/patients" className="self-start font-bold text-mint">
        Back to Patients
      </Link>
    </div>
  );
}

const LIST = "flex list-disc flex-col gap-1 pl-6";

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
