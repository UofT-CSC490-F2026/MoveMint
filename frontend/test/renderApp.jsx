// The whole app at one address, as a person would open it: router, sign-in and every screen.
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

/**
 * Render the app at `path`. account: a mock account to be signed in as ("mock-margaret", a patient;
 * "mock-lee", a clinician), or leave it out to start as the sign-in provider decides (signed out in mock mode,
 * or a stubbed real API).
 *
 * App and AuthProvider are imported here, not at the top: every test starts with fresh modules (setup.js), and
 * some stub VITE_* settings first, which the auth provider reads when it's imported.
 */
export async function renderApp(path = "/", { account } = {}) {
  if (account) sessionStorage.setItem("movemint.auth", JSON.stringify({ accessToken: `mock:${account}` }));
  const { default: App } = await import("@/App.jsx");
  const { AuthProvider } = await import("@/auth/AuthContext.jsx");
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}
