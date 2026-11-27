import Button from "../components/Button.jsx";

// Placeholder until the help screen is designed.
export default function Help() {
  return (
    <section className="max-w-2xl">
      <h1 className="text-display font-bold tracking-[-0.02em]">Help</h1>
      <p className="mt-4 text-lead text-ink-soft">
        If you feel unwell, stop exercising and sit down. If it is an emergency, call 911.
      </p>
      <p className="mt-4 text-body text-ink-soft">How-to guides and your clinician’s contact details will show here.</p>
      <Button to="/" variant="secondary" className="mt-10">
        Back to Today
      </Button>
    </section>
  );
}
