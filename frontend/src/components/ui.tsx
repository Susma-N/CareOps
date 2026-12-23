"use client";
import React from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

const STATUS_STYLES: Record<string, { bg: string; text: string; dot: string; label: string }> = {
  confirmed: { bg: "bg-emerald-500/10", text: "text-emerald-400", dot: "bg-emerald-400", label: "Confirmed" },
  completed: { bg: "bg-blue-500/10", text: "text-blue-400", dot: "bg-blue-400", label: "Completed" },
  pending: { bg: "bg-amber-500/10", text: "text-amber-400", dot: "bg-amber-400", label: "Pending" },
  no_show: { bg: "bg-red-500/10", text: "text-red-400", dot: "bg-red-400", label: "No Show" },
  cancelled: { bg: "bg-slate-500/10", text: "text-slate-400", dot: "bg-slate-400", label: "Cancelled" },
  overdue: { bg: "bg-red-500/10", text: "text-red-400", dot: "bg-red-400", label: "Overdue" },
  ok: { bg: "bg-emerald-500/10", text: "text-emerald-400", dot: "bg-emerald-400", label: "In Stock" },
  low: { bg: "bg-amber-500/10", text: "text-amber-400", dot: "bg-amber-400", label: "Low" },
  critical: { bg: "bg-red-500/10", text: "text-red-400", dot: "bg-red-400", label: "Critical" },
  success: { bg: "bg-emerald-500/10", text: "text-emerald-400", dot: "bg-emerald-400", label: "Success" },
  sent: { bg: "bg-emerald-500/10", text: "text-emerald-400", dot: "bg-emerald-400", label: "Sent" },
  skipped: { bg: "bg-slate-500/10", text: "text-slate-400", dot: "bg-slate-400", label: "Skipped" },
  unconfigured: { bg: "bg-amber-500/10", text: "text-amber-400", dot: "bg-amber-400", label: "Unconfigured" },
  failed: { bg: "bg-red-500/10", text: "text-red-400", dot: "bg-red-400", label: "Failed" },
  stored: { bg: "bg-blue-500/10", text: "text-blue-400", dot: "bg-blue-400", label: "Saved" },
  received: { bg: "bg-purple-500/10", text: "text-purple-400", dot: "bg-purple-400", label: "Received" },
};

export const AVATAR_COLORS = [
  "#4f6ef7",
  "#7c3aed",
  "#059669",
  "#dc2626",
  "#d97706",
  "#0891b2",
  "#be185d",
];

export function StatusBadge({ status }: { status: string }) {
  const s = STATUS_STYLES[status] || STATUS_STYLES.pending;
  return (
    <span className={`tag ${s.bg} ${s.text}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${s.dot}`} />
      {s.label}
    </span>
  );
}

export function Avatar({
  name,
  index = 0,
  size = 32,
}: {
  name: string;
  index?: number;
  size?: number;
}) {
  const ini = (name || "?")
    .split(" ")
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
  const color = AVATAR_COLORS[Math.abs(index) % AVATAR_COLORS.length];
  return (
    <div
      className="flex items-center justify-center rounded-full font-semibold text-white shrink-0"
      style={{
        width: size,
        height: size,
        fontSize: Math.max(10, Math.round(size * 0.36)),
        background: color,
      }}
    >
      {ini}
    </div>
  );
}

export function Modal({
  title,
  onClose,
  children,
  maxWidth = "max-w-lg",
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  maxWidth?: string;
}) {
  if (typeof document === "undefined") return null;
  return createPortal(
    <div className="fixed inset-0 z-[100] flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm">
      <div
        className={`fade-up w-full ${maxWidth} bg-[#1e2535] border border-[#2a3348] rounded-2xl shadow-2xl max-h-[90vh] flex flex-col`}
      >
        <div className="flex items-center justify-between px-5 py-4 border-b border-[#2a3348]">
          <h3 className="font-semibold text-white text-sm">{title}</h3>
          <button
            onClick={onClose}
            aria-label="Close modal"
            className="w-8 h-8 rounded-lg flex items-center justify-center text-[#8892a4] hover:text-white hover:bg-white/10 transition"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="p-5 overflow-y-auto">{children}</div>
      </div>
    </div>,
    document.body
  );
}

export function Button({
  children,
  variant = "primary",
  size = "md",
  className = "",
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md" | "lg";
}) {
  const sizes = {
    sm: "px-3 py-1.5 text-xs",
    md: "px-4 py-2 text-xs sm:text-sm",
    lg: "px-6 py-3 text-sm",
  };
  const variants = {
    primary: "grad-btn text-white",
    secondary: "bg-[#2a3348] hover:bg-[#36415c] text-[#e8ecf4]",
    ghost: "bg-transparent hover:bg-white/5 text-[#8892a4] hover:text-white",
    danger: "bg-red-500/10 hover:bg-red-500/20 text-red-400",
  };
  return (
    <button
      {...props}
      className={`inline-flex items-center justify-center gap-1.5 rounded-lg font-medium whitespace-nowrap shrink-0 transition disabled:opacity-50 disabled:cursor-not-allowed ${sizes[size]} ${variants[variant]} ${className}`}
    >
      {children}
    </button>
  );
}

export function LoadingState({ label = "Loading..." }: { label?: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-[#8892a4] text-sm gap-3">
      <div className="w-7 h-7 border-2 border-[#4f6ef7] border-t-transparent rounded-full animate-spin" />
      <span>{label}</span>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center py-14 px-6 text-center bg-[#1e2535] border border-[#2a3348] border-dashed rounded-2xl">
      <div className="text-base font-semibold text-white mb-1">{title}</div>
      <div className="text-xs text-[#8892a4] max-w-sm mb-4">{description}</div>
      {action}
    </div>
  );
}

export function PaginationControls({
  pagination,
  onPage,
}: {
  pagination?: {
    page: number;
    total: number;
    total_pages: number;
    has_next: boolean;
    has_prev: boolean;
  } | null;
  onPage: (nextPage: number) => void;
}) {
  if (!pagination || pagination.total_pages <= 1) return null;
  return (
    <div className="flex items-center justify-between gap-3 pt-3 text-xs text-[#8892a4]">
      <span>
        Page <strong className="text-white">{pagination.page}</strong> of{" "}
        <strong className="text-white">{pagination.total_pages}</strong> ({pagination.total} total)
      </span>
      <div className="flex gap-2">
        <Button
          size="sm"
          variant="secondary"
          disabled={!pagination.has_prev}
          onClick={() => onPage(pagination.page - 1)}
        >
          ← Prev
        </Button>
        <Button
          size="sm"
          variant="secondary"
          disabled={!pagination.has_next}
          onClick={() => onPage(pagination.page + 1)}
        >
          Next →
        </Button>
      </div>
    </div>
  );
}


export function formatRelativeTime(iso?: string | null): string {
  if (!iso) return "";
  const date = new Date(iso.endsWith("Z") ? iso : `${iso}Z`);
  const diffSec = Math.max(0, Math.round((Date.now() - date.getTime()) / 1000));
  if (diffSec < 60) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return date.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}
