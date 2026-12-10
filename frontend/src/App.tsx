import { Navigate } from "react-router";
import { useAuth } from "./useAuth";
import { Layout } from "./components/Layout";
import { LoginPage } from "./pages/Login";

export function LoginRoute() {
  return <LoginPage />;
}

export function Protected() {
  const { user, ready } = useAuth();
  if (!ready) {
    return <p className="p-8 text-muted">Checking your session…</p>;
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  return <Layout />;
}
