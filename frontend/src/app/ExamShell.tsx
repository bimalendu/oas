import { Outlet } from "react-router";

/** No navigation chrome during an exam; the runner draws its own header. */
export function ExamShell() {
  return (
    <div className="min-h-dvh bg-slate-50 text-slate-900">
      <Outlet />
    </div>
  );
}
