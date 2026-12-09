import { useCallback, useEffect, useRef, useState } from "react";

interface MessageEntry<T> {
  id: number;
  value: T;
}

export function useAutoDismiss<T>(durationMs = 5000) {
  const [entry, setEntry] = useState<MessageEntry<T> | null>(null);
  const nextId = useRef(0);

  const show = useCallback((value: T) => {
    nextId.current += 1;
    setEntry({ id: nextId.current, value });
  }, []);

  const clear = useCallback(() => {
    setEntry(null);
  }, []);

  useEffect(() => {
    if (!entry) return;

    const timer = window.setTimeout(() => {
      setEntry((current) => (current?.id === entry.id ? null : current));
    }, durationMs);

    return () => window.clearTimeout(timer);
  }, [durationMs, entry]);

  return { message: entry?.value ?? null, show, clear };
}
