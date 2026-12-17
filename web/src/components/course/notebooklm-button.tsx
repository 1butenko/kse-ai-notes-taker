"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCwIcon } from "lucide-react";
import { toast } from "sonner";

import { Button, buttonVariants } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  ApiError,
  authorizeNotebook,
  getNotebookImport,
  getNotebookStatus,
  refreshNotifications,
  startNotebookImport,
  type NotebookStatus,
} from "@/lib/api";
import { cn } from "@/lib/utils";

const NOTEBOOKLM_URL = "https://notebooklm.google.com/";
const POLL_MS = 2000;
// Set before the Google sign-in: the course whose import starts once the teacher is back.
const PENDING_KEY = "notebooklm-import";

function errorMessage(err: unknown) {
  return err instanceof ApiError ? err.message : "Couldn't reach the server. Please try again.";
}

const LOOK = "h-auto w-full items-baseline gap-2 rounded-xl px-4 py-3.5 text-[17px] leading-none";

/** The notebook in NotebookLM's app. The API names it `notebooks/<id>`; the app's address with
 * that id is not documented, so this is the address NotebookLM itself shows. */
function notebookUrl(notebook: string) {
  return `${NOTEBOOKLM_URL}notebook/${encodeURIComponent(notebook.split("/").pop() ?? "")}`;
}

/** `text` ("Connect", "Open in") then the NotebookLM logo, the word's capitals as tall as the
 * logo, then a spinner as tall as the logo while busy, all on the text's baseline. The logo is
 * a mask in the button's text colour, so it follows the theme. */
function Label({ text = "Connect", busy = false }: { text?: string; busy?: boolean }) {
  return (
    <>
      <span>{text}</span>
      <span
        aria-hidden="true"
        className="h-3 aspect-[738/78] bg-current [mask:url(/notebooklm-logo.png)_center/contain_no-repeat]"
      />
      {busy && <Spinner className="size-3" />}
    </>
  );
}

type NotebookLMButtonProps = {
  course: string;
  className?: string;
};

/** NotebookLM. With the API's import turned on, a click connects the teacher's Google account
 * (the import starts when they are back) and imports the course's syllabus, readings and
 * lecture notes into their notebook for the course; once the notebook exists the button opens
 * it, and a second button imports again. Otherwise it opens NotebookLM. */
export function NotebookLMButton({ course, className }: NotebookLMButtonProps) {
  const [status, setStatus] = useState<NotebookStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [running, setRunning] = useState(false);
  const [notebook, setNotebook] = useState<string | null>(null);
  const started = useRef(false);

  const start = useCallback(async () => {
    setBusy(true);
    try {
      const result = await startNotebookImport(course);
      setRunning(result.status === "running");
      if (result.notebook) setNotebook(result.notebook);
      // The bell toasts "NotebookLM import started" and keeps it.
      refreshNotifications();
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }, [course]);

  useEffect(() => {
    getNotebookStatus()
      .then(setStatus)
      .catch(() => setStatus({ enabled: false, connected: false, email: null }));
  }, []);

  // Back from Google with a pending import, or an import still running from earlier.
  useEffect(() => {
    if (!status?.connected || started.current) return;
    started.current = true;
    let pending = false;
    try {
      pending = sessionStorage.getItem(PENDING_KEY) === course;
      sessionStorage.removeItem(PENDING_KEY);
    } catch {}
    if (pending) {
      // Back from Google: the bell toasts "NotebookLM connected", then the import starts.
      refreshNotifications();
      void start();
      return;
    }
    getNotebookImport(course)
      .then((latest) => {
        setRunning(latest?.status === "running");
        setNotebook(latest?.notebook ?? null);
      })
      .catch(() => {});
  }, [status, course, start]);

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => {
      getNotebookImport(course)
        .then((latest) => {
          if (latest?.notebook) setNotebook(latest.notebook);
          if (latest?.status === "running") return;
          setRunning(false);
          // The bell toasts the result ("Imported into NotebookLM" or the failure) and keeps it.
          refreshNotifications();
        })
        .catch(() => {});
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [running, course]);

  if (!status?.enabled) {
    return (
      <a
        href={NOTEBOOKLM_URL}
        target="_blank"
        rel="noopener noreferrer"
        aria-label="Connect NotebookLM"
        className={cn(buttonVariants(), LOOK, className)}
      >
        <Label />
      </a>
    );
  }

  const connect = async () => {
    setBusy(true);
    try {
      const { url } = await authorizeNotebook();
      sessionStorage.setItem(PENDING_KEY, course);
      sessionStorage.setItem("notebooklm-return", window.location.pathname);
      window.location.href = url;
    } catch (err) {
      toast.error(errorMessage(err));
      setBusy(false);
    }
  };

  const working = busy || running;

  if (status.connected && notebook) {
    return (
      <div className={cn("flex gap-2", className)}>
        <a
          href={notebookUrl(notebook)}
          target="_blank"
          rel="noopener noreferrer"
          aria-label="Open the course notebook in NotebookLM"
          aria-busy={working}
          className={cn(buttonVariants(), LOOK, "min-w-0 flex-1")}
        >
          <Label text="Open in" busy={working} />
        </a>
        <Tooltip>
          <TooltipTrigger
            render={
              <Button
                variant="outline"
                aria-label="Import again into NotebookLM"
                disabled={working}
                onClick={() => void start()}
                className="h-auto rounded-xl px-3.5"
              />
            }
          >
            <RefreshCwIcon />
          </TooltipTrigger>
          <TooltipContent>Sync now (new materials and notes also sync every few minutes)</TooltipContent>
        </Tooltip>
      </div>
    );
  }

  return (
    <Button
      aria-label={
        status.connected ? "Import the course materials into NotebookLM" : "Connect NotebookLM"
      }
      aria-busy={working}
      disabled={working}
      onClick={() => (status.connected ? void start() : void connect())}
      className={cn(LOOK, className)}
    >
      <Label busy={working} />
    </Button>
  );
}
