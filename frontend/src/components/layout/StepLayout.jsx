import { CheckIcon } from "@/components/ui/Icons.jsx";

export const LINK = "font-bold text-mint underline";

/**
 * A short signed-out flow (sign in, accept a clinic invitation): the form in a card and, beside it on laptops,
 * the steps with the current one marked. Phones get a "Step 1 of 2" line instead, so the form stays near the
 * top. step = null shows the card alone. `below` sits under both (e.g. LinkCards).
 *
 * steps: [{ title, tip }]; title: the panel's heading, e.g. "Signing in takes 2 steps".
 */
export default function StepLayout({ steps, title, step = null, below = null, children }) {
  const showSteps = Boolean(step && steps?.length);
  return (
    // Tablets and laptops: centred in the space under the header (6rem) and the page padding, so a tall screen
    // splits the spare room above and below instead of leaving it all at the bottom.
    <div className="mx-auto flex w-full max-w-5xl flex-col justify-center gap-10 md:min-h-[calc(100dvh-11.5rem)] lg:min-h-[calc(100dvh-12.5rem)]">
      <div className={`grid gap-8 ${showSteps ? "lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]" : ""}`}>
        <div className="flex flex-col gap-4 rounded-control border-4 border-ink/20 p-6 sm:p-8">
          {showSteps && (
            <p className="text-lead font-bold text-mint lg:hidden">
              Step {step} of {steps.length}
            </p>
          )}
          {children}
        </div>
        {showSteps && <StepsPanel steps={steps} title={title} step={step} />}
      </div>
      {below}
    </div>
  );
}

/** The steps, done ones ticked and the current one ringed and named in words (never colour alone). */
function StepsPanel({ steps, title, step }) {
  return (
    <aside aria-labelledby="steps-heading" className="hidden flex-col gap-6 rounded-control bg-mint-pale p-8 lg:flex">
      <h2 id="steps-heading" className="text-title font-bold [text-wrap:balance]">
        {title}
      </h2>
      <ol className="flex flex-col gap-6">
        {steps.map(({ title: stepTitle, tip }, index) => {
          const number = index + 1;
          const done = number < step;
          const current = number === step;
          return (
            <li key={stepTitle} aria-current={current ? "step" : undefined} className="flex gap-4">
              <span
                className={[
                  "flex size-14 shrink-0 items-center justify-center rounded-full border-4 text-title font-bold",
                  done || current ? "border-mint bg-mint text-ground" : "border-ink-soft bg-ground text-ink-soft",
                  current ? "outline-4 outline-offset-4 outline-mint" : "",
                ].join(" ")}
              >
                {done ? <CheckIcon className="size-8" /> : number}
              </span>
              <div className="pt-1">
                <p className={`text-lead font-bold ${current ? "text-ink" : "text-ink-soft"}`}>{stepTitle}</p>
                <p className="text-body font-bold text-mint">{done ? "Done" : current ? "You are here" : "Next"}</p>
                {current && tip && <p className="mt-1 text-body text-ink-soft [text-wrap:pretty]">{tip}</p>}
              </div>
            </li>
          );
        })}
      </ol>
    </aside>
  );
}

/**
 * A heading and a row of small cards, each a question and what to do (a link, usually), with an optional icon
 * beside the question (decoration: the words carry the meaning). Falsy items are skipped.
 */
export function LinkCards({ id, heading, items }) {
  const cards = items.filter(Boolean);
  return (
    <section aria-labelledby={id} className="flex flex-col gap-4">
      <h2 id={id} className="text-title font-bold">
        {heading}
      </h2>
      <ul className={`grid gap-4 sm:grid-cols-2 ${cards.length === 3 ? "lg:grid-cols-3" : ""}`}>
        {cards.map(({ question, action, Icon }) => (
          <li key={question} className="flex gap-4 rounded-control border-2 border-ink/15 bg-ground-deep/50 p-5">
            {Icon && (
              <span className="flex size-12 shrink-0 items-center justify-center rounded-full bg-mint text-ground">
                <Icon className="size-7" />
              </span>
            )}
            <div className="flex min-w-0 flex-col gap-2">
              <p className="text-lead font-bold [text-wrap:balance]">{question}</p>
              <p className="text-body [text-wrap:pretty]">{action}</p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
