import { FileText, LayoutDashboard, LogOut, MessagesSquare, Shield, Users } from "lucide-react";
import { NavLink, Outlet } from "react-router";
import { useAuth } from "../useAuth";

const links = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/chat", label: "Secure Chat", icon: MessagesSquare, end: false },
  { to: "/documents", label: "Documents", icon: FileText, end: false },
  { to: "/users", label: "Users & Access", icon: Users, end: false },
  { to: "/redteam", label: "Red Team Lab", icon: Shield, end: false },
];

export function Layout() {
  const { user, logout } = useAuth();

  return (
    <div className="grid min-h-screen grid-cols-1 md:grid-cols-[240px_1fr]">
      <aside className="flex flex-col border-b border-line bg-navy-900 md:min-h-screen md:border-r md:border-b-0">
        <div className="px-5 py-6">
          <p className="text-xs tracking-[0.2em] text-accent uppercase">Harborline</p>
          <p className="mt-1 text-lg font-semibold">SecureRAG</p>
        </div>
        <nav className="flex gap-1 overflow-x-auto px-3 md:flex-col">
          {links.map((link) => (
            <NavLink
              key={link.to}
              to={link.to}
              end={link.end}
              className={({ isActive }) =>
                `flex items-center gap-2 rounded-md px-3 py-2 text-sm whitespace-nowrap ${
                  isActive ? "bg-navy-700 text-ink" : "text-muted hover:bg-navy-800 hover:text-ink"
                }`
              }
            >
              <link.icon size={16} />
              {link.label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto px-5 py-5 text-sm">
          <p className="font-medium">{user?.display_name}</p>
          <p className="text-muted">
            {user?.tenant_name} · {user?.role}
            {user?.is_admin ? " · admin" : ""}
          </p>
          <button
            type="button"
            className="mt-3 flex items-center gap-2 text-muted hover:text-ink"
            onClick={() => {
              void logout();
            }}
          >
            <LogOut size={16} />
            Log out
          </button>
        </div>
      </aside>
      <main className="px-5 py-6 md:px-8">
        <Outlet />
      </main>
    </div>
  );
}
