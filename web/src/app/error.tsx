"use client";

import { useEffect } from "react";

import { ErrorState } from "@/components/dashboard/error-state";

/** Any page that throws while rendering: a message and Try again, not a crash screen. */
export default function Error({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return <ErrorState retry={retry} />;
}
