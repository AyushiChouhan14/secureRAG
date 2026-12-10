import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router";
import { AuthProvider } from "./auth";
import { Protected, LoginRoute } from "./App";
import { ChatPage } from "./pages/Chat";
import { DocumentsPage } from "./pages/Documents";
import { OverviewPage } from "./pages/Overview";
import { RedTeamPage } from "./pages/RedTeam";
import { UsersPage } from "./pages/Users";
import "./index.css";

const router = createBrowserRouter([
  { path: "/login", element: <LoginRoute /> },
  {
    path: "/",
    element: <Protected />,
    children: [
      { index: true, element: <OverviewPage /> },
      { path: "chat", element: <ChatPage /> },
      { path: "documents", element: <DocumentsPage /> },
      { path: "users", element: <UsersPage /> },
      { path: "redteam", element: <RedTeamPage /> },
    ],
  },
]);

const root = document.getElementById("root");
if (!root) {
  throw new Error("Missing root element");
}

createRoot(root).render(
  <StrictMode>
    <AuthProvider>
      <RouterProvider router={router} />
    </AuthProvider>
  </StrictMode>,
);
