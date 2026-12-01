import { Component } from "react";
import Button from "@/components/ui/Button.jsx";
import { NO_EMERGENCY_SERVICES, URGENT_HELP } from "@/copy/safety.js";
import { BACK_TO_TODAY } from "@/copy/common.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

/**
 * Catches a crash in a page (MediaPipe, the camera, a bad answer from the server) so it doesn't blank the
 * whole app. Shows a calm page with a way home and the safety line, and keeps the nav around it usable.
 * Moving to another page (resetKey, the path) clears it. Also catches a code chunk that fails to load
 * after a deploy: Reload fetches the new one.
 */
export default class ErrorBoundary extends Component {
  state = { error: null };

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    reportError(error, info);
  }

  componentDidUpdate(previous) {
    if (this.state.error && previous.resetKey !== this.props.resetKey) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    const { home } = this.props;
    const updated = isStaleCode(this.state.error);
    return (
      <section role="alert" aria-labelledby="crash-heading" className="flex max-w-3xl flex-col gap-6">
        <PageTitle id="crash-heading">
          {updated ? "MoveMint has been updated" : "Something went wrong"}
        </PageTitle>
        <p className="text-lead [text-wrap:pretty]">
          {updated
            ? "Load the page again to get the new version."
            : "This page stopped working. Nothing you did caused it. Try loading it again."}
        </p>
        <p className="text-lead font-bold [text-wrap:pretty]">
          {URGENT_HELP} {NO_EMERGENCY_SERVICES}
        </p>
        <div className="flex flex-wrap gap-4">
          <Button onClick={() => window.location.reload()}>Load the page again</Button>
          {home && (
            <Button variant="secondary" to={home}>
              {home === "/" ? BACK_TO_TODAY : "Go to the start"}
            </Button>
          )}
        </div>
      </section>
    );
  }
}

/**
 * A screen's code couldn't be fetched: usually a tab left open across a deploy, asking for a file the new
 * version replaced (screens load when first opened, routes.jsx). Loading the page again fixes it.
 */
function isStaleCode(error) {
  return /dynamically imported module|Importing a module script failed|error loading dynamically imported/i.test(
    error?.message ?? "",
  );
}

/**
 * One structured line per crash, so it can be found in a browser log and later sent to the backend (9.7:
 * there's no endpoint for it yet). No personal details: the path has pseudonymous ids at most.
 */
function reportError(error, info) {
  console.error("movemint.crash", {
    name: error?.name,
    message: error?.message,
    path: window.location.pathname,
    stack: error?.stack?.split("\n").slice(0, 8).join("\n"),
    componentStack: info?.componentStack?.split("\n").slice(0, 8).join("\n"),
    at: new Date().toISOString(),
  });
}
