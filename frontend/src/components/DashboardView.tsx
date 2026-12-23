"use client";
import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
} from "recharts";
import { apiFetch } from "@/lib/api";
import {
  Avatar,
  Button,
  EmptyState,
  LoadingState,
  StatusBadge,
  formatRelativeTime,
} from "./ui";

export function DashboardView({ onNavigate }: { onNavigate: (view: string) => void }) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch("/api/v1/dashboard");
      setData(res);
    } catch (err: any) {
      toast.error(err?.message || "Failed to load dashboard");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) return <LoadingState label="Loading live dashboard..." />;
  if (!data) {
    return (
      <div className="p-6">
        <EmptyState
          title="Unable to load dashboard"
          description="Check that the FastAPI backend is running and try again."
          action={<Button onClick={load}>Retry</Button>}
        />
      </div>
    );
  }

  const stats = [
    {
      label: "Total Bookings",
      value: data.bookings.total,
      sub: `${data.bookings.upcoming} upcoming · ${data.bookings.pending} pending`,
      icon: "📅",
      color: "#4f6ef7",
      view: "bookings",
    },
    {
      label: "Completed Revenue",
      value: `$${Number(data.revenue.completed || 0).toLocaleString()}`,
      sub: `$${Number(data.revenue.projected || 0).toLocaleString()} projected`,
      icon: "💰",
      color: "#059669",
      view: "bookings",
    },
    {
      label: "Customers & Inbox",
      value: data.contacts.total,
      sub: `${data.contacts.unread_messages} unread · ${data.contacts.new_today} new today`,
      icon: "💬",
      color: "#7c3aed",
      view: "inbox",
    },
    {
      label: "Low Stock Alerts",
      value: data.inventory.low_stock_count,
      sub: `${data.inventory.critical_count} critical · ${data.inventory.total_items} tracked`,
      icon: "📦",
      color: "#ef4444",
      view: "inventory",
    },
  ];

  const chartData = [
    { name: "Confirmed", count: data.bookings.confirmed },
    { name: "Pending", count: data.bookings.pending },
    { name: "Completed (7d)", count: data.bookings.completed_this_week },
    { name: "No Shows", count: data.bookings.no_shows },
  ];

  const totalForms = Math.max(1, data.forms.total || 0);

  return (
    <div className="fade-up p-4 sm:p-6 space-y-5">
      <div className="flex flex-wrap justify-between items-start gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-white">{data.workspace_name}</h1>
          <p className="text-xs sm:text-sm text-[#8892a4] mt-0.5">
            Live operations overview pulled directly from your database.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="text-right text-xs hidden sm:block">
            <div className="font-semibold text-white">
              {new Date().toLocaleDateString("en-US", { weekday: "long" })}
            </div>
            <div className="text-[#8892a4]">
              {new Date().toLocaleDateString("en-US", {
                month: "long",
                day: "numeric",
                year: "numeric",
              })}
            </div>
          </div>
          <Button variant="secondary" size="sm" onClick={load}>
            ↻ Refresh
          </Button>
        </div>
      </div>

      {/* KPI cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3.5">
        {stats.map((s) => (
          <div
            key={s.label}
            onClick={() => onNavigate(s.view)}
            className="card-hover bg-[#1e2535] border border-[#2a3348] rounded-2xl p-4 cursor-pointer"
          >
            <div className="flex justify-between items-start mb-3">
              <div
                className="w-10 h-10 rounded-xl flex items-center justify-center text-lg"
                style={{ background: `${s.color}20` }}
              >
                {s.icon}
              </div>
              <div className="text-2xl font-bold text-white">{s.value}</div>
            </div>
            <div className="text-sm font-semibold text-white">{s.label}</div>
            <div className="text-xs text-[#8892a4] mt-0.5">{s.sub}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* Today's schedule + chart */}
        <div className="lg:col-span-2 space-y-4">
          <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5">
            <div className="flex justify-between items-center mb-3">
              <h2 className="text-sm font-semibold text-white">Today&apos;s Schedule</h2>
              <Button variant="ghost" size="sm" onClick={() => onNavigate("bookings")}>
                View all →
              </Button>
            </div>
            {data.today_schedule.length === 0 ? (
              <div className="text-xs text-[#8892a4] py-6 text-center">
                No appointments scheduled for today.
              </div>
            ) : (
              <div className="space-y-1">
                {data.today_schedule.map((b: any, i: number) => (
                  <div
                    key={b.id}
                    onClick={() => onNavigate("bookings")}
                    className="flex items-center gap-3 px-2 py-2.5 rounded-xl hover:bg-white/5 cursor-pointer transition"
                  >
                    <div className="w-16 text-xs font-semibold text-[#7c9ef7] shrink-0">
                      {b.time}
                    </div>
                    <Avatar name={b.client} index={i} size={32} />
                    <div className="flex-1 min-w-0">
                      <div className="text-sm font-medium text-white truncate">{b.client}</div>
                      <div className="text-xs text-[#8892a4] truncate">{b.service}</div>
                    </div>
                    <StatusBadge status={b.status} />
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5">
            <h2 className="text-sm font-semibold text-white mb-4">Booking Breakdown</h2>
            <div className="h-48">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#2a3348" vertical={false} />
                  <XAxis dataKey="name" stroke="#8892a4" fontSize={11} tickLine={false} />
                  <YAxis allowDecimals={false} stroke="#8892a4" fontSize={11} tickLine={false} />
                  <Tooltip
                    contentStyle={{
                      background: "#161b27",
                      border: "1px solid #2a3348",
                      borderRadius: 8,
                      fontSize: 12,
                    }}
                  />
                  <Bar dataKey="count" fill="#4f6ef7" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>

        {/* Alerts */}
        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5">
          <div className="flex justify-between items-center mb-3">
            <h2 className="text-sm font-semibold text-white">Action Needed</h2>
            <span className="tag bg-red-500/10 text-red-400">{data.alerts.length}</span>
          </div>
          {data.alerts.length === 0 ? (
            <div className="text-xs text-[#8892a4] py-10 text-center">
              All clear! No pending alerts right now.
            </div>
          ) : (
            <div className="space-y-2.5">
              {data.alerts.map((a: any, i: number) => {
                const palette =
                  a.type === "error"
                    ? "border-red-500/25 bg-red-500/5 text-red-400"
                    : a.type === "warning"
                    ? "border-amber-500/25 bg-amber-500/5 text-amber-400"
                    : "border-[#4f6ef7]/25 bg-[#4f6ef7]/5 text-[#7c9ef7]";
                return (
                  <div key={i} className={`p-3 rounded-xl border ${palette}`}>
                    <p className="text-xs text-[#e8ecf4] mb-1.5 leading-relaxed">{a.message}</p>
                    <button
                      onClick={() => onNavigate(a.view)}
                      className="text-xs font-semibold hover:underline"
                    >
                      {a.action} →
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Bottom grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5">
          <div className="flex justify-between items-center mb-3">
            <h2 className="text-sm font-semibold text-white">Recent Conversations</h2>
            <Button variant="ghost" size="sm" onClick={() => onNavigate("inbox")}>
              Open →
            </Button>
          </div>
          {data.recent_conversations.length === 0 ? (
            <div className="text-xs text-[#8892a4] py-6 text-center">No messages yet.</div>
          ) : (
            <div className="space-y-2">
              {data.recent_conversations.map((c: any, i: number) => (
                <div
                  key={c.contact_id}
                  onClick={() => onNavigate("inbox")}
                  className="flex items-center gap-2.5 p-2 rounded-xl hover:bg-white/5 cursor-pointer"
                >
                  <Avatar name={c.name} index={i} size={32} />
                  <div className="flex-1 min-w-0">
                    <div className="flex justify-between text-xs">
                      <span className="font-medium text-white truncate">{c.name}</span>
                      <span className="text-[#8892a4] text-[10px]">
                        {formatRelativeTime(c.sent_at)}
                      </span>
                    </div>
                    <div className="text-[11px] text-[#8892a4] truncate">{c.last}</div>
                  </div>
                  {c.unread && <span className="w-2 h-2 rounded-full bg-[#4f6ef7] shrink-0" />}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5">
          <div className="flex justify-between items-center mb-3">
            <h2 className="text-sm font-semibold text-white">Form Completion</h2>
            <Button variant="ghost" size="sm" onClick={() => onNavigate("forms")}>
              View →
            </Button>
          </div>
          {[
            ["Completed", data.forms.completed, "#34d399"],
            ["Pending", data.forms.pending, "#fbbf24"],
            ["Overdue", data.forms.overdue, "#f87171"],
          ].map(([label, val, color]: any) => (
            <div key={label} className="mb-3">
              <div className="flex justify-between text-xs mb-1">
                <span className="text-[#8892a4]">{label}</span>
                <span className="text-white font-semibold">
                  {val}/{data.forms.total}
                </span>
              </div>
              <div className="h-2 bg-[#2a3348] rounded-full overflow-hidden">
                <div
                  className="h-full rounded-full transition-all"
                  style={{ width: `${(val / totalForms) * 100}%`, background: color }}
                />
              </div>
            </div>
          ))}
        </div>

        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5">
          <h2 className="text-sm font-semibold text-white mb-3">Recent Activity</h2>
          {data.recent_activities.length === 0 ? (
            <div className="text-xs text-[#8892a4] py-6 text-center">No activity logged yet.</div>
          ) : (
            <div className="space-y-2.5 max-h-56 overflow-y-auto pr-1">
              {data.recent_activities.map((act: any) => (
                <div key={act.id} className="text-xs border-b border-[#2a3348] pb-2 last:border-0">
                  <div className="text-[#e8ecf4] leading-snug">{act.summary}</div>
                  <div className="text-[10px] text-[#8892a4] mt-0.5">
                    {act.actor} · {formatRelativeTime(act.created_at)}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
