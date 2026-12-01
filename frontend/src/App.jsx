import { Suspense, useEffect } from "react";
import { Navigate, Route, Routes, matchPath, useLocation } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext.jsx";
import IdleTimeout from "@/auth/IdleTimeout.jsx";
import AppShell from "@/components/layout/AppShell.jsx";
import Button from "@/components/ui/Button.jsx";
import ErrorBoundary from "@/components/layout/ErrorBoundary.jsx";
import { hasInvite } from "@/lib/invite.js";
import { APP_NAME, ROUTES, mayView } from "@/routes.jsx";
import { OFFLINE_TITLE } from "@/copy/common.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

/** Every screen and who may see it are listed in routes.jsx; this shows the right one, or sends people home. */
export default function App() {
  const auth = useAuth();
  const { pathname } = useLocation();
  const { status, user } = auth;
  const patient = status === "signedIn" && user.role === "patient";
  const clinician = status === "signedIn" && user.role === "clinician";
  const who = { status, patient, clinician, head: clinician && user.clinic?.myRole === "head", invite: hasInvite() };
  const home = {
    signedOut: "/welcome",
    needsCode: "/join",
    needsInviteAccept: "/clinician-invite",
    noClinic: "/no-clinic",
    signedIn: clinician ? "/clinician/patients" : "/",
  }[status];

  // "Today · MoveMint": each screen has its own title, so screen readers and browser tabs tell them apart.
  const title = ROUTES.find((route) => route.title && matchPath(route.path, pathname))?.title;
  useEffect(() => {
    document.title = title ? `${title} · ${APP_NAME}` : APP_NAME;
  }, [title]);

  if (status === "loading" || status === "offline") {
    return (
      <AppShell nav={false}>
        {status === "loading" ? (
          <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
            Opening MoveMint…
          </p>
        ) : (
          <section role="alert" className="max-w-2xl">
            <PageTitle>{OFFLINE_TITLE}</PageTitle>
            <p className="mt-3 text-lead text-ink-soft">Check that your internet is on, then try again.</p>
            <Button size="hero" className="mt-8" onClick={() => auth.retry()}>
              Try again
            </Button>
          </section>
        )}
      </AppShell>
    );
  }

  const element = ({ page: Page, redirect, access }) => {
    if (redirect) return <Navigate to={redirect} replace />;
    return mayView(access, who) ? <Page /> : <Navigate to={home} replace />;
  };

  return (
    <AppShell nav={patient ? "patient" : who.head ? "head" : clinician ? "clinician" : false}>
      <ErrorBoundary resetKey={pathname} home={home}>
        {/* While a screen's code loads (the first time a clinician page or a session opens). */}
        <Suspense
          fallback={
            <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
              Opening…
            </p>
          }
        >
          <Routes>
            {ROUTES.map((route) => (
              <Route key={route.path} path={route.path} element={element(route)} />
            ))}
            <Route path="*" element={<Navigate to={home} replace />} />
          </Routes>
        </Suspense>
      </ErrorBoundary>
      {status === "signedIn" && <IdleTimeout />}
    </AppShell>
  );
}
