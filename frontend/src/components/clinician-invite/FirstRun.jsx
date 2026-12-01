import { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext.jsx";
import { AlertEmailSection } from "@/components/settings/AlertEmailSection.jsx";
import { NameSection } from "@/components/settings/NameSection.jsx";
import Button from "@/components/ui/Button.jsx";
import { HeadingLevel } from "@/components/ui/Heading.jsx";
import { TimeZoneSection } from "@/components/settings/TimeZoneSection.jsx";
import PageTitle from "@/components/ui/PageTitle.jsx";
import { firstRun } from "@/components/clinician-invite/parts.jsx";

/** Step 3, once: the details their patients' alerts depend on. */
export function FirstRun() {
  const auth = useAuth();
  const navigate = useNavigate();
  const headingRef = useRef(null);
  useEffect(() => headingRef.current?.focus(), []);
  return (
    <div className="flex max-w-3xl flex-col gap-6 text-base">
      <header>
        <PageTitle ref={headingRef} tabIndex={-1} audience="clinician">
          Welcome to {auth.user.clinic?.name ?? "your clinic"}
        </PageTitle>
        <p className="mt-1 text-ink-soft">
          Check these before you start. “I feel unwell” alerts about your patients go to the email below, with the time
          in your time zone. You can change them later in Settings.
        </p>
      </header>
      <div className="clinician-compact flex flex-col gap-6 rounded-xl border border-ink/15 bg-white/70 p-5">
        <HeadingLevel level={2}>
          <NameSection />
          <AlertEmailSection />
          <TimeZoneSection clinician />
        </HeadingLevel>
      </div>
      <Button
        className="self-start"
        onClick={() => (firstRun.set(false), navigate("/clinician/patients", { replace: true }))}
      >
        Go to my patients
      </Button>
    </div>
  );
}
