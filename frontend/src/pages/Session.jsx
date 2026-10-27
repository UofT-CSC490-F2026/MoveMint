import { useParams } from "react-router-dom";
import { getExercise } from "../data/exercises.js";
import Button from "../components/Button.jsx";
import Pictogram from "../components/Pictogram.jsx";

// Placeholder: the live exercise screen (safety check, camera, reps) is the next build.
export default function Session() {
  const { exerciseId } = useParams();
  const exercise = getExercise(exerciseId);
  return (
    <section className="max-w-2xl">
      {exercise && <Pictogram name={exercise.pictogram} className="size-20 text-mint" />}
      <h1 className="mt-6 text-display font-bold tracking-[-0.02em]">{exercise ? exercise.name : "Exercise"}</h1>
      {exercise && <p className="mt-4 text-lead text-ink-soft">{exercise.instructions}</p>}
      <p className="mt-4 text-body text-ink-soft">The exercise screen is being built.</p>
      <Button to="/" variant="secondary" className="mt-10">
        Back to Today
      </Button>
    </section>
  );
}
