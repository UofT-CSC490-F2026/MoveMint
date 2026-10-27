import Button from "../components/Button.jsx";

// Placeholder until the progress screen is designed.
export default function Progress() {
  return (
    <section className="max-w-2xl">
      <h1 className="text-display font-bold tracking-[-0.02em]">My Progress</h1>
      <p className="mt-4 text-lead text-ink-soft">Your sessions and how you are improving will show here.</p>
      <Button to="/" variant="secondary" className="mt-10">
        Back to Today
      </Button>
    </section>
  );
}
