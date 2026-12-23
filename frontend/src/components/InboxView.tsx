"use client";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { apiFetch } from "@/lib/api";
import {
  Avatar,
  Button,
  EmptyState,
  LoadingState,
  Modal,
  StatusBadge,
  formatRelativeTime,
} from "./ui";

export function InboxView() {
  const [convs, setConvs] = useState<any[]>([]);
  const [contacts, setContacts] = useState<any[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [activeContact, setActiveContact] = useState<any>(null);
  const [messages, setMessages] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [channelFilter, setChannelFilter] = useState("all");
  const [draft, setDraft] = useState("");
  const [channel, setChannel] = useState<"email" | "sms">("email");
  const [sending, setSending] = useState(false);
  const [suggesting, setSuggesting] = useState(false);
  const [aiMeta, setAiMeta] = useState<string | null>(null);
  const [showNewMsg, setShowNewMsg] = useState(false);
  const [newContactId, setNewContactId] = useState("");
  const endRef = useRef<HTMLDivElement>(null);

  const loadConvs = useCallback(async () => {
    try {
      const qs = new URLSearchParams();
      if (search.trim()) qs.set("search", search.trim());
      if (channelFilter !== "all") qs.set("channel", channelFilter);
      const data = await apiFetch(`/api/v1/inbox/conversations?${qs.toString()}`);
      setConvs(data.conversations || []);
      if (!activeId && data.conversations?.length) {
        setActiveId(data.conversations[0].contact_id);
      }
    } catch (err: any) {
      toast.error(err?.message || "Failed to load inbox");
    } finally {
      setLoading(false);
    }
  }, [search, channelFilter, activeId]);

  const loadThread = useCallback(async (cid: string) => {
    try {
      const data = await apiFetch(`/api/v1/inbox/conversations/${cid}/messages`);
      setActiveContact(data.contact);
      setMessages(data.messages || []);
      setConvs((prev) =>
        prev.map((c) => (c.contact_id === cid ? { ...c, unread_count: 0 } : c))
      );
      setTimeout(() => endRef.current?.scrollIntoView({ behavior: "smooth" }), 50);
    } catch (err: any) {
      toast.error(err?.message || "Failed to load conversation");
    }
  }, []);

  useEffect(() => {
    loadConvs();
  }, [loadConvs]);

  useEffect(() => {
    if (activeId) loadThread(activeId);
  }, [activeId, loadThread]);

  const sendMessage = async () => {
    if (!activeId || !draft.trim()) return;
    setSending(true);
    try {
      const res = await apiFetch("/api/v1/inbox/messages", {
        method: "POST",
        body: JSON.stringify({
          contact_id: activeId,
          content: draft.trim(),
          channel,
          direction: "outbound",
        }),
      });
      setDraft("");
      setAiMeta(null);
      if (res.delivery_status === "sent") {
        toast.success(`Message delivered via ${channel.toUpperCase()}`);
      } else {
        toast.info(res.delivery_detail || "Saved locally (external integration not configured).");
      }
      await loadThread(activeId);
      await loadConvs();
    } catch (err: any) {
      toast.error(err?.message || "Failed to send message");
    } finally {
      setSending(false);
    }
  };

  const suggestReply = async () => {
    if (!activeId) return;
    setSuggesting(true);
    try {
      const res = await apiFetch("/api/v1/inbox/ai-suggest", {
        method: "POST",
        body: JSON.stringify({ contact_id: activeId }),
      });
      setDraft(res.suggestion);
      setAiMeta(
        res.source === "gemini"
          ? `Drafted by Gemini (${res.model})`
          : "Template suggestion (configure GEMINI_API_KEY on backend for live Gemini replies)"
      );
      toast.success(res.source === "gemini" ? "Gemini reply drafted" : "Template reply suggested");
    } catch (err: any) {
      toast.error(err?.message || "AI suggestion failed");
    } finally {
      setSuggesting(false);
    }
  };

  const openNewConversation = async () => {
    try {
      const res = await apiFetch("/api/v1/contacts");
      setContacts(res.contacts || []);
      setNewContactId(res.contacts?.[0]?.id || "");
      setShowNewMsg(true);
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  if (loading) return <LoadingState label="Loading unified inbox..." />;

  return (
    <div className="fade-up flex flex-col md:flex-row h-[calc(100vh-53px)] overflow-hidden">
      {/* Conversations list */}
      <div className="w-full md:w-72 border-b md:border-b-0 md:border-r border-[#2a3348] flex flex-col bg-[#161b27] shrink-0 max-h-64 md:max-h-full">
        <div className="p-4 border-b border-[#2a3348] space-y-2.5">
          <div className="flex justify-between items-center">
            <h1 className="text-base font-semibold text-white">Unified Inbox</h1>
            <Button variant="secondary" size="sm" onClick={openNewConversation}>
              + New
            </Button>
          </div>
          <input
            placeholder="Search conversations..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="text-xs py-2"
          />
          <div className="flex gap-1.5">
            {["all", "email", "sms"].map((ch) => (
              <button
                key={ch}
                onClick={() => setChannelFilter(ch)}
                className={`px-2.5 py-1 rounded-full text-[11px] font-medium capitalize border transition ${
                  channelFilter === ch
                    ? "bg-[#4f6ef7] border-[#4f6ef7] text-white"
                    : "bg-transparent border-[#2a3348] text-[#8892a4]"
                }`}
              >
                {ch}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1 overflow-y-auto">
          {convs.length === 0 ? (
            <div className="p-6 text-center text-xs text-[#8892a4]">
              No conversations yet. Start one with any contact.
            </div>
          ) : (
            convs.map((c, idx) => (
              <button
                key={c.contact_id}
                onClick={() => setActiveId(c.contact_id)}
                className={`w-full flex items-start gap-2.5 p-3.5 border-b border-[#2a3348] text-left transition ${
                  activeId === c.contact_id
                    ? "bg-white/5 border-l-2 border-l-[#4f6ef7]"
                    : "hover:bg-white/[0.03] border-l-2 border-l-transparent"
                }`}
              >
                <div className="relative">
                  <Avatar name={c.contact_name} index={idx} size={34} />
                  {c.unread_count > 0 && (
                    <span className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-[#4f6ef7] text-white text-[9px] font-bold flex items-center justify-center">
                      {c.unread_count}
                    </span>
                  )}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex justify-between items-center gap-1">
                    <span className="text-xs font-semibold text-white truncate">
                      {c.contact_name}
                    </span>
                    <span className="text-[10px] text-[#8892a4] shrink-0">
                      {formatRelativeTime(c.last_sent_at)}
                    </span>
                  </div>
                  <div className="text-[11px] text-[#8892a4] truncate mt-0.5">
                    {c.last_message}
                  </div>
                  <div className="flex items-center gap-1.5 mt-1">
                    <span className="tag bg-[#2a3348] text-[#8892a4] text-[10px] uppercase">
                      {c.channel}
                    </span>
                    {c.automation_paused && (
                      <span className="tag bg-amber-500/10 text-amber-400 text-[10px]">
                        Paused
                      </span>
                    )}
                  </div>
                </div>
              </button>
            ))
          )}
        </div>
      </div>

      {/* Active Thread */}
      <div className="flex-1 flex flex-col overflow-hidden bg-[#0f1117]">
        {!activeId || !activeContact ? (
          <div className="flex-1 flex items-center justify-center p-6">
            <EmptyState
              title="Select a conversation"
              description="Choose a customer thread from the left or start a new conversation."
              action={<Button onClick={openNewConversation}>Start Conversation</Button>}
            />
          </div>
        ) : (
          <>
            <div className="flex flex-wrap justify-between items-center gap-2 px-5 py-3 border-b border-[#2a3348] bg-[#161b27]">
              <div className="flex items-center gap-3">
                <Avatar name={activeContact.name} size={36} />
                <div>
                  <div className="text-sm font-semibold text-white">{activeContact.name}</div>
                  <div className="text-[11px] text-[#8892a4]">
                    {activeContact.email || "No email"} · {activeContact.phone || "No phone"}
                  </div>
                </div>
              </div>
              <div className="flex items-center gap-2">
                {activeContact.automation_paused && (
                  <span className="tag bg-amber-500/10 text-amber-400">
                    Automation Paused (manual reply active)
                  </span>
                )}
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-3">
              {messages.length === 0 ? (
                <div className="text-center text-xs text-[#8892a4] py-12">
                  No messages in this thread yet.
                </div>
              ) : (
                messages.map((m) => {
                  const isOut = m.direction === "outbound";
                  const isAuto = m.direction === "automated";
                  return (
                    <div
                      key={m.id}
                      className={`slide-in max-w-md ${isOut || isAuto ? "ml-auto" : ""}`}
                    >
                      <div
                        className={`${
                          isAuto ? "msg-auto" : isOut ? "msg-out" : "msg-in"
                        } px-4 py-2.5 text-xs sm:text-sm text-white whitespace-pre-wrap`}
                      >
                        {m.content}
                      </div>
                      <div
                        className={`flex items-center gap-2 text-[10px] text-[#8892a4] mt-1 ${
                          isOut || isAuto ? "justify-end" : ""
                        }`}
                      >
                        <span className="uppercase">{m.channel}</span>
                        <span>{formatRelativeTime(m.sent_at)}</span>
                        {isAuto && <span className="text-emerald-400">Automated</span>}
                        {(isOut || isAuto) && m.delivery_status && (
                          <StatusBadge status={m.delivery_status} />
                        )}
                      </div>
                    </div>
                  );
                })
              )}
              <div ref={endRef} />
            </div>

            <div className="p-4 border-t border-[#2a3348] bg-[#161b27] space-y-2">
              {aiMeta && (
                <div className="text-[11px] text-[#7c9ef7] bg-[#4f6ef7]/10 border border-[#4f6ef7]/20 rounded-lg px-3 py-1.5">
                  ✨ {aiMeta}
                </div>
              )}
              <div className="flex flex-col sm:flex-row gap-2">
                <select
                  value={channel}
                  onChange={(e) => setChannel(e.target.value as "email" | "sms")}
                  className="sm:w-28 text-xs py-2"
                >
                  <option value="email">Email</option>
                  <option value="sms">SMS</option>
                </select>
                <textarea
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      sendMessage();
                    }
                  }}
                  rows={1}
                  placeholder="Write a reply... (Enter to send)"
                  className="flex-1 resize-none py-2 text-xs sm:text-sm"
                />
                <Button onClick={sendMessage} disabled={!draft.trim() || sending}>
                  {sending ? "Sending..." : "Send ↑"}
                </Button>
              </div>
              <div className="flex items-center gap-4">
                <button
                  onClick={suggestReply}
                  disabled={suggesting}
                  className="text-xs text-[#8892a4] hover:text-[#7c9ef7] transition disabled:opacity-50"
                >
                  {suggesting ? "Generating..." : "🤖 AI Suggest Reply"}
                </button>
              </div>
            </div>
          </>
        )}
      </div>

      {showNewMsg && (
        <Modal title="Start Conversation" onClose={() => setShowNewMsg(false)}>
          {contacts.length === 0 ? (
            <p className="text-xs text-[#8892a4]">Create a contact first before messaging.</p>
          ) : (
            <div className="space-y-4">
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Contact</label>
                <select value={newContactId} onChange={(e) => setNewContactId(e.target.value)}>
                  {contacts.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.email || c.phone || "No contact info"})
                    </option>
                  ))}
                </select>
              </div>
              <Button
                className="w-full"
                onClick={() => {
                  if (newContactId) setActiveId(newContactId);
                  setShowNewMsg(false);
                }}
              >
                Open Thread
              </Button>
            </div>
          )}
        </Modal>
      )}
    </div>
  );
}
