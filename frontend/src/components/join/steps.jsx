// What each step of joining asks: its title, words, field and button. Yes/No questions (the free account's
// self-check, lib/joinFlow.js QUESTION_STEPS) have `choices` instead of a field and a Continue button.
import TextField from "@/components/ui/TextField.jsx";

const YES_NO = [
  { value: "yes", label: "Yes" },
  { value: "no", label: "No" },
];

/** A question answered by pressing Yes or No. */
const question = (title, intro, choices = YES_NO, field = null) => ({ title, intro, choices, field });

const RED_FLAGS = [
  "Chest pain or pressure, or getting very short of breath, when you are active",
  "Fainting, or feeling dizzy often",
  "A doctor told you not to exercise, or only with someone watching",
  "Surgery, a broken bone, or a fall that hurt you, in the last 3 months",
];

export const STEP_CONTENT = {
  redFlags: () =>
    question(
      "Before you start: do any of these apply to you?",
      "We ask so the exercises are safe for you.",
      [
        { value: "yes", label: "Yes, one or more" },
        { value: "no", label: "No, none of these" },
      ],
      <ul className="flex list-disc flex-col gap-2 pl-8 text-lead [text-wrap:pretty]">
        {RED_FLAGS.map((flag) => (
          <li key={flag}>{flag}</li>
        ))}
      </ul>,
    ),
  fallen: () => question("Have you fallen in the last year?", "Count any fall, even if you weren’t hurt."),
  aid: () => question("Do you use a walker or a cane?", "Even only sometimes, or only outside."),
  chairStand: () =>
    question(
      "Can you stand up from a chair without using your hands?",
      "Think of a normal dining chair. Don’t try it now: answer from what you know.",
    ),
  trainingConsent: () =>
    question(
      "Can MoveMint use your exercise recordings to get better?",
      "Only the positions of your joints are kept, never video. They help us improve how MoveMint counts and coaches. Your answer changes nothing else, and you can change it any time in Settings.",
      [
        { value: "yes", label: "Yes, you can use them" },
        { value: "no", label: "No, thank you" },
      ],
    ),
  code: ({ values, set, errors, inputRef }) => ({
    title: "Enter your code",
    intro: "Your care team gave you a code with 8 letters and numbers. It may be on a letter or in an email.",
    field: (
      <TextField
        ref={inputRef}
        label="Code from your care team"
        size="code"
        autoComplete="off"
        autoCapitalize="characters"
        spellCheck={false}
        maxLength={12}
        value={values.code}
        onChange={set("code")}
        error={errors.code}
        inputClassName="max-w-md"
      />
    ),
  }),
  name: ({ values, set, errors, inputRef }) => ({
    title: "What should we call you?",
    field: (
      <TextField
        ref={inputRef}
        label="Your first name"
        autoComplete="given-name"
        maxLength={100}
        value={values.name}
        onChange={set("name")}
        error={errors.name}
        inputClassName="max-w-xl"
      />
    ),
  }),
  born: ({ values, set, errors, inputRef, free }) => ({
    title: "What year were you born?",
    intro: free
      ? "MoveMint is for adults. We only keep the year."
      : "Your care team uses your age to choose exercises that suit you. We only keep the year.",
    field: (
      <TextField
        ref={inputRef}
        label="Year you were born"
        hint="4 numbers, like 1948"
        inputMode="numeric"
        autoComplete="bday-year"
        maxLength={4}
        value={values.born}
        onChange={set("born")}
        error={errors.born}
        inputClassName="tabular max-w-xs"
      />
    ),
  }),
  email: ({ values, set, errors, inputRef }) => ({
    title: "What is your email?",
    intro: "You will use it to sign in. There is no password: each time, we email you a code with 8 numbers.",
    action: "Email me a code",
    field: (
      <TextField
        ref={inputRef}
        label="Email"
        type="email"
        inputMode="email"
        autoComplete="email"
        autoCapitalize="none"
        spellCheck={false}
        value={values.email}
        onChange={set("email")}
        error={errors.email}
      />
    ),
  }),
  verify: ({ values, set, errors, inputRef }) => ({
    title: "Check your email",
    intro: `We sent a code with 6 numbers to ${values.email}. Type it here. It can take a minute to arrive; check your junk mail too.`,
    action: "Make my account",
    field: (
      <TextField
        ref={inputRef}
        label="Code from the email"
        size="code"
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={6}
        value={values.verify}
        onChange={set("verify")}
        error={errors.verify}
        inputClassName="max-w-xs"
      />
    ),
  }),
};
