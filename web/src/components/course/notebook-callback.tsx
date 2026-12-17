"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { CircleAlertIcon } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { buttonVariants } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { ApiError, finishNotebookAuthorization } from "@/lib/api";

function returnPath() {
  try {
    const path = sessionStorage.getItem("notebooklm-return");
    sessionStorage.removeItem("notebooklm-return");
    return path?.startsWith("/") && !path.startsWith("//") ? path : "/";
  } catch {
    return "/";
  }
}

/** Hands Google's code to the API, then goes back to the course the teacher came from. */
export function NotebookCallback({
  code,
  state,
  error,
}: {
  code: string;
  state: string;
  error: string;
}) {
  const router = useRouter();
  const [failure, setFailure] = useState<string | null>(
    error || !code || !state
      ? "Google did not connect. Try again from the course page."
      : null,
  );
  const [back, setBack] = useState("/");
  const sent = useRef(false);

  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    const path = returnPath();
    setBack(path);
    if (failure) return;
    let course = "";
    try {
      course = sessionStorage.getItem("notebooklm-import") ?? "";
    } catch {}
    finishNotebookAuthorization(code, state, course)
      .then(() => router.replace(path))
      .catch((err) =>
        setFailure(err instanceof ApiError ? err.message : "Couldn't reach the server."),
      );
  }, [code, state, failure, router]);

  if (failure) {
    return (
      <Alert variant="destructive" className="max-w-lg">
        <CircleAlertIcon />
        <AlertTitle>Couldn&apos;t connect your Google account</AlertTitle>
        <AlertDescription className="flex flex-col gap-3">
          <span>{failure}</span>
          <Link href={back} className={buttonVariants({ variant: "outline", size: "sm" })}>
            Back
          </Link>
        </AlertDescription>
      </Alert>
    );
  }
  return (
    <p className="flex items-center gap-2 text-muted-foreground">
      <Spinner />
      Connecting your Google account…
    </p>
  );
}
