"use client";

import { useEffect } from "react";

import { ErrorState } from "@/components/dashboard/error-state";

import "./globals.css";

/** An error in the root layout itself. It replaces the whole document, so it brings its own. */
export default function GlobalError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col">
        <title>Something went wrong · KSE Materials</title>
        <ErrorState retry={retry} />
      </body>
    </html>
  );
}
