"use client";
import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { apiFetch } from "@/lib/api";
import {
  Button,
  EmptyState,
  LoadingState,
  Modal,
  PaginationControls,
  StatusBadge,
  formatRelativeTime,
} from "./ui";

export function InventoryView() {
  const [items, setItems] = useState<any[]>([]);
  const [page, setPage] = useState(1);
  const [pagination, setPagination] = useState<any>(null);
  const [counts, setCounts] = useState({ total: 0, low: 0, critical: 0 });
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [txItem, setTxItem] = useState<any>(null);
  const [txs, setTxs] = useState<any[]>([]);
  const [form, setForm] = useState({
    name: "",
    sku: "",
    category: "Supplies",
    quantity: 10,
    low_threshold: 5,
    unit: "pcs",
    unit_cost: 0,
  });

  const load = useCallback(async () => {
    try {
      const qs = new URLSearchParams({ page: String(page), page_size: "12" });
      if (search.trim()) qs.set("search", search.trim());
      const res = await apiFetch(`/api/v1/inventory?${qs.toString()}`);
      setItems(res.items || []);
      setPagination(res.pagination || null);
      setCounts({
        total: res.total || 0,
        low: res.low_stock_count || 0,
        critical: res.critical_count || 0,
      });
    } catch (err: any) {
      toast.error(err?.message || "Failed to load inventory");
    } finally {
      setLoading(false);
    }
  }, [search, page]);

  useEffect(() => {
    load();
  }, [load]);

  const addItem = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/inventory", {
        method: "POST",
        body: JSON.stringify({
          ...form,
          quantity: Number(form.quantity),
          low_threshold: Number(form.low_threshold),
          unit_cost: Number(form.unit_cost),
          max_quantity: Math.max(Number(form.quantity) * 2, Number(form.low_threshold) * 3, 20),
        }),
      });
      toast.success("Inventory item added");
      setShowAdd(false);
      setForm({ name: "", sku: "", category: "Supplies", quantity: 10, low_threshold: 5, unit: "pcs", unit_cost: 0 });
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const adjust = async (item: any, delta: number, changeType: "restock" | "usage") => {
    try {
      await apiFetch(`/api/v1/inventory/${item.id}/adjust`, {
        method: "POST",
        body: JSON.stringify({
          quantity_delta: delta,
          change_type: changeType,
          reason: changeType === "restock" ? "Quick restock" : "Manual usage",
        }),
      });
      toast.success(`${item.name}: ${delta > 0 ? "+" : ""}${delta} ${item.unit}`);
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const openHistory = async (item: any) => {
    setTxItem(item);
    try {
      const res = await apiFetch(`/api/v1/inventory/${item.id}/transactions`);
      setTxs(res.transactions || []);
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  if (loading) return <LoadingState label="Loading inventory..." />;

  return (
    <div className="fade-up p-4 sm:p-6 space-y-5">
      <div className="flex flex-wrap justify-between items-center gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-white">Inventory</h1>
          <p className="text-xs text-[#8892a4]">Real-time stock tracking, movement logs, and low-stock alerts.</p>
        </div>
        <div className="flex gap-2">
          <input
            placeholder="Search items..."
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }}
            className="w-44 sm:w-56 text-xs py-2"
          />
          <Button onClick={() => setShowAdd(true)}>+ Add Item</Button>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-3.5">
        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-4 text-center">
          <div className="text-2xl font-bold text-white">{counts.total}</div>
          <div className="text-xs text-[#8892a4] mt-0.5">Total Items</div>
        </div>
        <div className="bg-red-500/5 border border-red-500/20 rounded-2xl p-4 text-center">
          <div className="text-2xl font-bold text-red-400">{counts.low}</div>
          <div className="text-xs text-[#8892a4] mt-0.5">Low / Critical</div>
        </div>
        <div className="bg-emerald-500/5 border border-emerald-500/20 rounded-2xl p-4 text-center">
          <div className="text-2xl font-bold text-emerald-400">
            {Math.max(0, counts.total - counts.low)}
          </div>
          <div className="text-xs text-[#8892a4] mt-0.5">Well Stocked</div>
        </div>
      </div>

      {items.length === 0 ? (
        <EmptyState
          title="No inventory items"
          description="Add supplies to track quantities and receive automatic low-stock alerts."
          action={<Button onClick={() => setShowAdd(true)}>+ Add Item</Button>}
        />
      ) : (
        <div className="space-y-3">
          {items.map((item) => {
            const isAlert = item.status !== "ok";
            const pct = Math.min(100, (item.quantity / Math.max(1, item.low_threshold * 2)) * 100);
            return (
              <div
                key={item.id}
                className={`card-hover bg-[#1e2535] border rounded-2xl p-4 flex flex-wrap items-center gap-4 ${
                  item.status === "critical"
                    ? "border-red-500/35"
                    : item.status === "low"
                    ? "border-amber-500/35"
                    : "border-[#2a3348]"
                }`}
              >
                <div
                  className={`w-11 h-11 rounded-xl flex items-center justify-center text-lg shrink-0 ${
                    isAlert ? "bg-red-500/10" : "bg-[#2a3348]"
                  }`}
                >
                  📦
                </div>
                <div className="flex-1 min-w-[200px]">
                  <div className="flex items-center gap-2 flex-wrap mb-1">
                    <span className="text-sm font-semibold text-white">{item.name}</span>
                    <StatusBadge status={item.status} />
                    {item.sku && <span className="text-[10px] text-[#8892a4]">{item.sku}</span>}
                  </div>
                  <div className="h-1.5 bg-[#2a3348] rounded-full overflow-hidden max-w-[200px] mb-1">
                    <div
                      className="h-full rounded-full transition-all"
                      style={{
                        width: `${pct}%`,
                        background:
                          item.status === "critical"
                            ? "#ef4444"
                            : item.status === "low"
                            ? "#f59e0b"
                            : "#34d399",
                      }}
                    />
                  </div>
                  <div className="text-[11px] text-[#8892a4]">
                    {item.category} · Alert threshold: {item.low_threshold} {item.unit}
                  </div>
                </div>
                <div className="text-right min-w-[70px]">
                  <div
                    className={`text-2xl font-bold ${
                      item.status === "critical"
                        ? "text-red-400"
                        : item.status === "low"
                        ? "text-amber-400"
                        : "text-white"
                    }`}
                  >
                    {item.quantity}
                  </div>
                  <div className="text-[11px] text-[#8892a4]">{item.unit}</div>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <Button size="sm" variant="secondary" onClick={() => adjust(item, 10, "restock")}>
                    +10 Restock
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => adjust(item, -1, "usage")}>
                    -1 Use
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => openHistory(item)}>
                    History
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}
      <PaginationControls pagination={pagination} onPage={setPage} />

      {showAdd && (
        <Modal title="Add Inventory Item" onClose={() => setShowAdd(false)}>
          <form onSubmit={addItem} className="space-y-3.5">
            <div className="grid sm:grid-cols-2 gap-3">
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Item Name *</label>
                <input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Consultation Packs" />
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">SKU</label>
                <input value={form.sku} onChange={(e) => setForm({ ...form, sku: e.target.value })} placeholder="PKG-001" />
              </div>
            </div>
            <div className="grid sm:grid-cols-3 gap-3">
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Quantity *</label>
                <input type="number" min={0} required value={form.quantity} onChange={(e) => setForm({ ...form, quantity: Number(e.target.value) })} />
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Low Threshold</label>
                <input type="number" min={0} value={form.low_threshold} onChange={(e) => setForm({ ...form, low_threshold: Number(e.target.value) })} />
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Unit</label>
                <select value={form.unit} onChange={(e) => setForm({ ...form, unit: e.target.value })}>
                  {["pcs", "boxes", "kits", "sets", "bottles", "packs", "units"].map((u) => (
                    <option key={u}>{u}</option>
                  ))}
                </select>
              </div>
            </div>
            <Button type="submit" className="w-full">Add Item</Button>
          </form>
        </Modal>
      )}

      {txItem && (
        <Modal title={`Movement History — ${txItem.name}`} onClose={() => setTxItem(null)}>
          {txs.length === 0 ? (
            <div className="text-xs text-[#8892a4] py-4">No transactions recorded.</div>
          ) : (
            <div className="space-y-2 max-h-80 overflow-y-auto">
              {txs.map((t) => (
                <div key={t.id} className="flex justify-between items-center bg-[#161b27] border border-[#2a3348] rounded-xl px-3.5 py-2.5 text-xs">
                  <div>
                    <div className="text-white font-medium capitalize">{t.change_type} · {t.reason}</div>
                    <div className="text-[10px] text-[#8892a4]">{formatRelativeTime(t.created_at)}</div>
                  </div>
                  <div className="text-right">
                    <div className={t.quantity_delta >= 0 ? "text-emerald-400 font-semibold" : "text-red-400 font-semibold"}>
                      {t.quantity_delta >= 0 ? "+" : ""}{t.quantity_delta}
                    </div>
                    <div className="text-[10px] text-[#8892a4]">After: {t.quantity_after}</div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Modal>
      )}
    </div>
  );
}
