import { Navigate, Route, Routes } from "react-router-dom";
import AppShell from "./components/AppShell.jsx";
import Today from "./pages/Today.jsx";
import Progress from "./pages/Progress.jsx";
import Help from "./pages/Help.jsx";
import Session from "./pages/Session.jsx";

export default function App() {
  return (
    <AppShell>
      <Routes>
        <Route path="/" element={<Today />} />
        <Route path="/progress" element={<Progress />} />
        <Route path="/help" element={<Help />} />
        <Route path="/session/:exerciseId" element={<Session />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppShell>
  );
}
