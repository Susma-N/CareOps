"use client";
import React from "react";
import { Button } from "@/components/ui";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-6 text-center">
      <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-8 max-w-md w-full space-y-4">
        <div className="text-3xl">⚠️</div>
        <h2 className="text-lg font-bold text-white">Something went wrong</h2>
        <p className="text-xs text-[#8892a4]">
          {error?.message || "An unexpected error occurred while rendering this view."}
        </p>
        <Button onClick={reset} className="w-full">
          Try Again
        </Button>
      </div>
    </div>
  );
}
