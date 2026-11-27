"use client";

import { useRef, type ReactNode } from "react";

/** Closes the surrounding <details> menu when one of its links is followed. */
export function MenuCloser({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  return (
    <div
      ref={ref}
      onClick={(e) => {
        if ((e.target as HTMLElement).closest("a")) ref.current?.closest("details")?.removeAttribute("open");
      }}
    >
      {children}
    </div>
  );
}
