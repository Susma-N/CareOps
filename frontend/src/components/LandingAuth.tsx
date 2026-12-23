"use client";
import React, { useState } from "react";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import { Button, Modal } from "./ui";

export function LandingAuth() {
  const { login, signup } = useAuth();
  const [authMode, setAuthMode] = useState<"login" | "signup" | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [businessName, setBusinessName] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const feats = [
    ["📥", "Unified Inbox", "All email & SMS threads in one workspace with AI-assisted replies."],
    ["📅", "Smart Bookings", "Public booking pages with overlap protection and status tracking."],
    ["📋", "Form Automation", "Post-booking forms dispatched and tracked through completion."],
    ["📦", "Inventory Alerts", "Real-time stock logs and automatic low-stock alerts."],
    ["⚡", "Event Automation", "Transparent rules that run your operations around the clock."],
    ["📊", "Live Dashboard", "Dynamic KPIs aggregated straight from your database."],
  ];

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      if (authMode === "login") {
        await login(email.trim(), password);
        toast.success("Welcome back to CareOps!");
      } else {
        await signup(email.trim(), password, fullName.trim(), businessName.trim() || undefined);
        toast.success("Account created! Let's finish setting up your workspace.");
      }
      setAuthMode(null);
    } catch (err: any) {
      toast.error(err?.message || "Authentication failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="min-h-screen"
      style={{
        background:
          "radial-gradient(ellipse at 20% 0%, rgba(79,110,247,.14) 0%, transparent 55%), radial-gradient(ellipse at 80% 100%, rgba(124,58,237,.11) 0%, transparent 55%), #0f1117",
      }}
    >
      <nav className="flex items-center justify-between max-w-6xl mx-auto px-6 py-5">
        <div className="flex items-center gap-2.5">
          <div className="grad-btn w-9 h-9 rounded-xl flex items-center justify-center text-white font-bold text-lg">
            C
          </div>
          <span className="text-lg font-bold text-white">CareOps</span>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={() => setAuthMode("login")}
            className="text-sm text-[#8892a4] hover:text-white transition px-2 py-1"
          >
            Sign In
          </button>
          <Button onClick={() => setAuthMode("signup")}>Get Started →</Button>
        </div>
      </nav>

      <div className="max-w-4xl mx-auto px-6 pt-14 pb-10 text-center">
        <div className="fade-up inline-flex items-center gap-2 bg-[#4f6ef7]/10 border border-[#4f6ef7]/25 text-[#7c9ef7] text-xs font-semibold px-3.5 py-1.5 rounded-full mb-7">
          <span className="pulse2 w-1.5 h-1.5 rounded-full bg-[#4f6ef7]" />
          Built for Service Businesses
        </div>
        <h1 className="fade-up text-4xl sm:text-6xl font-bold text-white leading-tight mb-5">
          Stop Juggling Tools.
          <br />
          <span className="grad-text">Start Operating.</span>
        </h1>
        <p className="fade-up text-base sm:text-lg text-[#8892a4] mb-9 max-w-xl mx-auto">
          Replace five disconnected apps with one full-stack workspace for leads, bookings,
          conversations, forms, inventory, and automation.
        </p>
        <div className="fade-up flex flex-wrap gap-3 justify-center mb-14">
          <Button size="lg" onClick={() => setAuthMode("signup")}>
            Launch Platform →
          </Button>
          <Button size="lg" variant="secondary" onClick={() => setAuthMode("login")}>
            Sign In to Workspace
          </Button>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-6 max-w-2xl mx-auto">
          {[
            ["8-Step", "Onboarding"],
            ["0", "Double Bookings"],
            ["24/7", "Automation"],
            ["100%", "DB-Backed"],
          ].map(([v, l]) => (
            <div key={l}>
              <div className="grad-text text-2xl sm:text-3xl font-bold">{v}</div>
              <div className="text-xs text-[#8892a4] mt-1">{l}</div>
            </div>
          ))}
        </div>
      </div>

      <div className="max-w-6xl mx-auto px-6 py-10">
        <h2 className="text-center text-2xl font-bold text-white mb-8">
          Everything your service business needs
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {feats.map(([icon, title, desc]) => (
            <div
              key={title}
              onClick={() => setAuthMode("signup")}
              className="card-hover bg-[#161b27] border border-[#2a3348] rounded-2xl p-6 cursor-pointer"
            >
              <div className="text-2xl mb-3">{icon}</div>
              <div className="font-semibold text-white mb-1.5 text-sm">{title}</div>
              <div className="text-xs text-[#8892a4] leading-relaxed">{desc}</div>
            </div>
          ))}
        </div>
      </div>

      <div className="max-w-2xl mx-auto px-6 pt-6 pb-20 text-center">
        <div className="bg-gradient-to-br from-[#4f6ef7]/15 to-[#7c3aed]/10 border border-[#4f6ef7]/20 rounded-3xl p-10">
          <h2 className="text-2xl font-bold text-white mb-3">Ready to Eliminate Tool Chaos?</h2>
          <p className="text-sm text-[#8892a4] mb-6">
            Create your isolated workspace and start managing operations in minutes.
          </p>
          <Button size="lg" onClick={() => setAuthMode("signup")}>
            Create Free Workspace
          </Button>
        </div>
      </div>

      {authMode && (
        <Modal
          title={authMode === "login" ? "Sign in to CareOps" : "Create your CareOps Workspace"}
          onClose={() => setAuthMode(null)}
          maxWidth="max-w-md"
        >
          <form onSubmit={handleSubmit} className="space-y-4">
            {authMode === "signup" && (
              <>
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1.5 font-medium">
                    Full Name
                  </label>
                  <input
                    required
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Alex Rivera"
                  />
                </div>
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1.5 font-medium">
                    Business Name
                  </label>
                  <input
                    value={businessName}
                    onChange={(e) => setBusinessName(e.target.value)}
                    placeholder="CareOps Wellness Clinic"
                  />
                </div>
              </>
            )}
            <div>
              <label className="text-xs text-[#8892a4] block mb-1.5 font-medium">
                Email Address
              </label>
              <input
                required
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@business.com"
              />
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1.5 font-medium">Password</label>
              <input
                required
                type="password"
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={authMode === "signup" ? "At least 6 characters" : "Enter password"}
              />
            </div>

            <Button type="submit" disabled={submitting} className="w-full py-2.5">
              {submitting
                ? "Please wait..."
                : authMode === "login"
                ? "Sign In"
                : "Create Workspace"}
            </Button>

            {authMode === "login" && process.env.NODE_ENV !== "production" && (
              <div className="bg-[#161b27] border border-[#2a3348] rounded-xl p-3 text-xs text-[#8892a4] flex items-center justify-between gap-2">
                <div>
                  Demo account: <span className="text-white">demo@careops.app</span>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setEmail("demo@careops.app");
                    setPassword("CareOps123!");
                  }}
                  className="text-[#7c9ef7] hover:underline font-medium shrink-0"
                >
                  Fill Demo
                </button>
              </div>
            )}

            <div className="text-center text-xs text-[#8892a4] pt-1">
              {authMode === "login" ? (
                <>
                  Need a workspace?{" "}
                  <button
                    type="button"
                    onClick={() => setAuthMode("signup")}
                    className="text-[#7c9ef7] hover:underline font-medium"
                  >
                    Create one
                  </button>
                </>
              ) : (
                <>
                  Already have an account?{" "}
                  <button
                    type="button"
                    onClick={() => setAuthMode("login")}
                    className="text-[#7c9ef7] hover:underline font-medium"
                  >
                    Sign in
                  </button>
                </>
              )}
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
