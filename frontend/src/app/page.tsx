"use client";
import React, { useState } from "react";
import { Menu, X } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { LandingAuth } from "@/components/LandingAuth";
import { OnboardingView } from "@/components/OnboardingView";
import { DashboardView } from "@/components/DashboardView";
import { InboxView } from "@/components/InboxView";
import { BookingsView } from "@/components/BookingsView";
import { ContactsView } from "@/components/ContactsView";
import { FormsView } from "@/components/FormsView";
import { InventoryView } from "@/components/InventoryView";
import { AutomationView } from "@/components/AutomationView";
import { SettingsView } from "@/components/SettingsView";
import { Avatar, LoadingState } from "@/components/ui";

const NAV_ITEMS = [
  { id: "dashboard", icon: "📊", label: "Dashboard" },
  { id: "inbox", icon: "💬", label: "Inbox" },
  { id: "bookings", icon: "📅", label: "Bookings" },
  { id: "contacts", icon: "👤", label: "Contacts" },
  { id: "forms", icon: "📋", label: "Forms" },
  { id: "inventory", icon: "📦", label: "Inventory" },
  { id: "automation", icon: "⚡", label: "Automation" },
  { id: "settings", icon: "⚙️", label: "Settings" },
];

export default function HomePage() {
  const { user, workspace, loading, logout } = useAuth();
  const [view, setView] = useState("dashboard");
  const [skipOnboarding, setSkipOnboarding] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#0f1117]">
        <LoadingState label="Loading CareOps workspace..." />
      </div>
    );
  }

  if (!user) return <LandingAuth />;

  if (workspace && !workspace.is_active && !skipOnboarding) {
    return <OnboardingView onDone={() => setSkipOnboarding(true)} />;
  }

  const navigate = (next: string) => {
    setView(next);
    setDrawerOpen(false);
  };

  const renderView = () => {
    switch (view) {
      case "inbox": return <InboxView />;
      case "bookings": return <BookingsView />;
      case "contacts": return <ContactsView />;
      case "forms": return <FormsView />;
      case "inventory": return <InventoryView />;
      case "automation": return <AutomationView />;
      case "settings": return <SettingsView />;
      default: return <DashboardView onNavigate={navigate} />;
    }
  };

  const sidebarContent = (
    <div className="flex flex-col h-full bg-[#161b27] border-r border-[#2a3348]">
      <div className="p-4 border-b border-[#2a3348] flex items-center justify-between">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="grad-btn w-8 h-8 rounded-lg flex items-center justify-center text-white font-bold shrink-0">
            C
          </div>
          <div className="min-w-0">
            <div className="text-sm font-bold text-white leading-tight">CareOps</div>
            <div className="text-[11px] text-[#8892a4] truncate">
              {workspace?.name || "Operations Hub"}
            </div>
          </div>
        </div>
        <button
          onClick={() => setDrawerOpen(false)}
          className="lg:hidden text-[#8892a4] hover:text-white p-1"
          aria-label="Close navigation"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      <nav className="flex-1 p-2.5 space-y-0.5 overflow-y-auto">
        {NAV_ITEMS.map((item) => {
          const active = view === item.id;
          return (
            <button
              key={item.id}
              onClick={() => navigate(item.id)}
              className={`nav-item w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-xs sm:text-[13px] text-left ${
                active
                  ? "active bg-[#4f6ef7]/10 text-[#7c9ef7] font-semibold"
                  : "text-[#8892a4] hover:bg-white/5 hover:text-white"
              }`}
            >
              <span className="text-sm">{item.icon}</span>
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      <div className="p-3 border-t border-[#2a3348] space-y-2">
        <div className="flex items-center gap-2.5 px-2">
          <Avatar name={user.full_name} size={30} />
          <div className="min-w-0 flex-1">
            <div className="text-xs font-semibold text-white truncate">{user.full_name}</div>
            <div className="text-[10px] text-[#8892a4] capitalize">{user.role}</div>
          </div>
        </div>
        <button
          onClick={logout}
          className="w-full text-left px-2.5 py-1.5 text-xs text-[#8892a4] hover:text-white rounded-lg hover:bg-white/5 transition"
        >
          ← Sign Out
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex h-screen overflow-hidden bg-[#0f1117]">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:block w-56 shrink-0 h-full">{sidebarContent}</aside>

      {/* Mobile Drawer */}
      {drawerOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="w-64 h-full">{sidebarContent}</div>
          <div
            className="flex-1 bg-black/60 backdrop-blur-sm"
            onClick={() => setDrawerOpen(false)}
          />
        </div>
      )}

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        <header className="sticky top-0 z-20 bg-[#0f1117]/95 backdrop-blur border-b border-[#2a3348] px-4 py-2.5 flex items-center justify-between gap-2 shrink-0">
          <div className="flex items-center gap-2.5">
            <button
              onClick={() => setDrawerOpen(true)}
              className="lg:hidden p-1.5 rounded-lg bg-[#1e2535] border border-[#2a3348] text-white"
              aria-label="Open navigation"
            >
              <Menu className="w-4 h-4" />
            </button>
            <span className="pulse2 w-2 h-2 rounded-full bg-emerald-400" />
            <span className="text-xs text-[#8892a4] hidden sm:inline">
              Connected to CareOps API
            </span>
          </div>
          <div className="flex items-center gap-2">
            {workspace?.slug && (
              <a
                href={`/book/${workspace.slug}`}
                target="_blank"
                rel="noreferrer"
                className="text-xs px-3 py-1.5 rounded-lg bg-[#1e2535] border border-[#2a3348] text-[#c9d1e0] hover:border-[#4f6ef7] transition"
              >
                🔗 Public Booking
              </a>
            )}
          </div>
        </header>

        <main className="flex-1 overflow-y-auto">{renderView()}</main>
      </div>
    </div>
  );
}
