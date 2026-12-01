// What each step of joining asks: its title, words, field and button.
import TextField from "@/components/ui/TextField.jsx";

export const STEP_CONTENT = {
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
  born: ({ values, set, errors, inputRef }) => ({
    title: "What year were you born?",
    intro: "Your care team uses your age to choose exercises that suit you. We only keep the year.",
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
