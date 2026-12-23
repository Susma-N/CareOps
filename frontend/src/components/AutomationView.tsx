"use client";
import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { apiFetch } from "@/lib/api";
import { Button, LoadingState, Modal, PaginationControls, StatusBadge, formatRelativeTime } from "./ui";

export function AutomationView() {
  const [rules, setRules] = useState<any[]>([]);
  const [logs, setLogs] = useState<any[]>([]);
  const [logPage, setLogPage] = useState(1);
  const [logPagination, setLogPagination] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({
    name: "",
    trigger: "booking_created",
    action: "send_email",
    channel: "email",
    template: "booking_confirmation",
    description: "",
  });

  const load = useCallback(async () => {
    try {
      const [rRes, lRes] = await Promise.all([
        apiFetch("/api/v1/automation"),
        apiFetch(`/api/v1/automation/logs?page=${logPage}&page_size=15`),
      ]);
      setRules(rRes.rules || []);
      setLogs(lRes.logs || []);
      setLogPagination(lRes.pagination || null);
    } catch (err: any) {
      toast.error(err?.message || "Failed to load automation rules");
    } finally {
      setLoading(false);
    }
  }, [logPage]);

  useEffect(() => {
    load();
  }, [load]);

  const toggleRule = async (rule: any) => {
    try {
      const upd = await apiFetch(`/api/v1/automation/${rule.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !rule.is_active }),
      });
      setRules((prev) => prev.map((r) => (r.id === rule.id ? upd : r)));
      toast.success(`${rule.name} ${upd.is_active ? "enabled" : "disabled"}`);
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const createRule = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/automation", { method: "POST", body: JSON.stringify(form) });
      toast.success("Automation rule created");
      setShowNew(false);
      setForm({ name: "", trigger: "booking_created", action: "send_email", channel: "email", template: "booking_confirmation", description: "" });
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  if (loading) return <LoadingState label="Loading automation engine..." />;

  return (
    <div className="fade-up p-4 sm:p-6 space-y-5">
      <div className="flex flex-wrap justify-between items-center gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-white">Automation Rules</h1>
          <p className="text-xs text-[#8892a4]">Event-based rules backed by database execution logs.</p>
        </div>
        <Button onClick={() => setShowNew(true)}>+ Custom Rule</Button>
      </div>

      <div className="bg-amber-500/5 border border-amber-500/20 rounded-xl p-3.5 text-xs text-[#c9d1e0]">
        <strong className="text-amber-400">Honest Execution:</strong> If SendGrid or Twilio
        credentials are not configured, outreach actions are logged as{" "}
        <span className="text-amber-400 font-medium">unconfigured</span> instead of simulating delivery.
      </div>

      <div className="space-y-2.5">
        {rules.map((r) => (
          <div key={r.id} className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-4 flex items-center gap-3">
            <span
              className="w-2 h-2 rounded-full shrink-0"
              style={{ background: r.is_active ? "#34d399" : "#4b5563" }}
            />
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-sm font-semibold text-white">{r.name}</span>
                <span className="tag bg-[#4f6ef7]/15 text-[#7c9ef7] text-[10px]">{r.trigger}</span>
                <span className="text-[#8892a4] text-xs">→</span>
                <span className="tag bg-purple-500/15 text-purple-300 text-[10px]">{r.action}</span>
                <span className="tag bg-[#2a3348] text-[#8892a4] text-[10px] uppercase">{r.channel}</span>
              </div>
              <div className="text-[11px] text-[#8892a4] mt-1">
                {r.description || "Custom event rule"} · {r.run_count} runs
              </div>
            </div>
            <button
              onClick={() => toggleRule(r)}
              aria-label={`Toggle ${r.name}`}
              className="w-11 h-6 rounded-full relative transition shrink-0"
              style={{ background: r.is_active ? "#4f6ef7" : "#2a3348" }}
            >
              <span
                className="w-5 h-5 rounded-full bg-white absolute top-0.5 transition-all"
                style={{ left: r.is_active ? 22 : 2 }}
              />
            </button>
          </div>
        ))}
      </div>

      <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5">
        <h2 className="text-sm font-semibold text-white mb-3">Execution Log</h2>
        {logs.length === 0 ? (
          <div className="text-xs text-[#8892a4] py-4">
            No automation events triggered yet. Create a contact, booking, or restock alert to see logs.
          </div>
        ) : (
          <div className="space-y-2 max-h-80 overflow-y-auto">
            {logs.map((l) => (
              <div
                key={l.id}
                className="flex flex-wrap items-center justify-between gap-2 text-xs py-2 border-b border-[#2a3348] last:border-0"
              >
                <div className="min-w-0 flex-1">
                  <div className="text-white font-medium">{l.rule_name}</div>
                  <div className="text-[11px] text-[#8892a4] truncate">{l.detail}</div>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge status={l.status} />
                  <span className="text-[10px] text-[#8892a4] w-16 text-right">
                    {formatRelativeTime(l.triggered_at)}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
        <PaginationControls pagination={logPagination} onPage={setLogPage} />
      </div>

      {showNew && (
        <Modal title="Create Automation Rule" onClose={() => setShowNew(false)}>
          <form onSubmit={createRule} className="space-y-3.5">
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Rule Name *</label>
              <input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Send SMS Confirmation" />
            </div>
            <div className="grid sm:grid-cols-2 gap-3">
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Trigger</label>
                <select value={form.trigger} onChange={(e) => setForm({ ...form, trigger: e.target.value })}>
                  <option value="contact_created">contact_created</option>
                  <option value="booking_created">booking_created</option>
                  <option value="booking_completed">booking_completed</option>
                  <option value="form_pending_3_days">form_pending_3_days</option>
                  <option value="inventory_below_threshold">inventory_below_threshold</option>
                  <option value="staff_reply_sent">staff_reply_sent</option>
                </select>
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Action</label>
                <select value={form.action} onChange={(e) => setForm({ ...form, action: e.target.value })}>
                  <option value="send_email">send_email</option>
                  <option value="send_sms">send_sms</option>
                  <option value="create_alert">create_alert</option>
                  <option value="pause_automation">pause_automation</option>
                </select>
              </div>
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Description</label>
              <input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </div>
            <Button type="submit" className="w-full">Save Rule</Button>
          </form>
        </Modal>
      )}
    </div>
  );
}
