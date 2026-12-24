import React, { useEffect } from 'react';
import { CheckCircle2, AlertCircle, X } from 'lucide-react';

export interface ToastNotice {
  id: number;
  kind: 'success' | 'error';
  message: string;
}

interface ActionToastProps {
  toast: ToastNotice | null;
  onDismiss: () => void;
  durationMs?: number;
}

export const ActionToast: React.FC<ActionToastProps> = ({
  toast,
  onDismiss,
  durationMs = 3500,
}) => {
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => {
      onDismiss();
    }, durationMs);
    return () => window.clearTimeout(timer);
  }, [toast, durationMs, onDismiss]);

  if (!toast) return null;

  const isSuccess = toast.kind === 'success';
  return (
    <div
      role="status"
      aria-live="polite"
      className={`fixed bottom-5 right-5 z-50 max-w-sm rounded-xl border px-3.5 py-2.5 shadow-lg flex items-start space-x-2.5 text-xs font-semibold transition ${
        isSuccess
          ? 'bg-[#171717] text-[#F5F0E6] border-[#F28C28]/70'
          : 'bg-red-50 text-red-800 border-red-300'
      }`}
    >
      {isSuccess ? (
        <CheckCircle2 className="w-4 h-4 text-[#F28C28] shrink-0 mt-0.5" />
      ) : (
        <AlertCircle className="w-4 h-4 text-red-600 shrink-0 mt-0.5" />
      )}
      <span className="leading-snug flex-1">{toast.message}</span>
      <button
        type="button"
        onClick={onDismiss}
        aria-label="Dismiss notification"
        className={`shrink-0 rounded p-0.5 transition ${
          isSuccess ? 'text-[#A39E93] hover:text-white hover:bg-white/10' : 'text-red-600 hover:bg-red-100'
        }`}
      >
        <X className="w-3.5 h-3.5" />
      </button>
    </div>
  );
};
