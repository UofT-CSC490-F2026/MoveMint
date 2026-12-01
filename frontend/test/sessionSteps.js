// The first steps of an exercise session, as a patient goes through them: tick the safety check, then
// "I'm ready" on How to do it. Shared by every test that starts a session.
import { screen } from "@testing-library/react";

const T = { timeout: 5000 };

/** Tick the four safety items and press "I'm ready". */
export async function passSafetyCheck(user) {
  await screen.findAllByRole("checkbox", {}, T);
  for (const box of screen.getAllByRole("checkbox")) await user.click(box);
  await user.click(screen.getByRole("button", { name: /I’m ready/ }));
}

/** "I'm ready" on How to do it. */
export async function passHowToDoIt(user) {
  await screen.findByRole("heading", { name: "How to do it" }, T);
  await user.click(screen.getByRole("button", { name: /I’m ready/ }));
}

/** From the safety check to the exercise (or camera setup): both first steps. */
export async function startExercise(user) {
  await passSafetyCheck(user);
  await passHowToDoIt(user);
}
