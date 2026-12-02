import Button from "@/components/ui/Button.jsx";

/** The Back button, when the flow offers one. */
export function BackButton({ onBack }) {
  if (!onBack) return null;
  return (
    <Button variant="secondary" onClick={onBack}>
      Back
    </Button>
  );
}
