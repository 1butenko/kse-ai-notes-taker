"use client";

import { useRef, useState, type ReactNode } from "react";
import { BookOpenIcon, ChevronDownIcon, EyeIcon, InboxIcon, UploadIcon } from "lucide-react";
import { toast } from "sonner";

import { autoMatch } from "@/components/course/auto-match";
import { FileRow } from "@/components/dashboard/course-plan";
import { useFileViewer } from "@/components/dashboard/file-viewer";
import { BooksPanel } from "@/components/dashboard/mapping-parts";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ItemGroup } from "@/components/ui/item";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Spinner } from "@/components/ui/spinner";
import {
  ApiError,
  dismissUnassigned,
  fileName,
  uploadFiles,
  type PlanView,
  type SavedFile,
} from "@/lib/api";
import { formatSize } from "@/lib/format";

type MaterialsPanelProps = {
  plan: PlanView;
  courseId?: number;
  /** The syllabus files, shown above the readings. */
  syllabusFiles: SavedFile[];
  readingFiles: SavedFile[];
  onPlan: (plan: PlanView) => void;
  onUploaded: () => void;
};

function errorMessage(err: unknown) {
  return err instanceof ApiError ? err.message : "Couldn't reach the server.";
}

/** How many lectures read from this file, whole or as an excerpt. */
function lecturesUsing(plan: PlanView, path: string) {
  return plan.sessions.filter((s) =>
    s.files.some((f) => f.path === path || f.excerpt?.book === path),
  ).length;
}

export function PanelTitle({ id, title, count }: { id: string; title: string; count: number }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <h2 id={id} className="text-base">
        {title}
      </h2>
      <span className="text-sm text-muted-foreground tabular-nums">{count}</span>
    </div>
  );
}

/** A panel heading that folds its list away; open at first. */
function PanelSection({
  id,
  title,
  count,
  children,
}: {
  id: string;
  title: string;
  count: number;
  children: ReactNode;
}) {
  return (
    <Collapsible defaultOpen className="flex flex-col">
      <h2 id={id} className="text-base">
        <CollapsibleTrigger className="group flex w-full items-center gap-2 rounded-sm text-left outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">
          <span className="flex-1">{title}</span>
          <span className="text-sm font-normal text-muted-foreground tabular-nums">{count}</span>
          <ChevronDownIcon
            className="size-4 shrink-0 text-muted-foreground transition-transform duration-300 ease-out group-data-[panel-open]:rotate-180 motion-reduce:transition-none"
            aria-hidden="true"
          />
        </CollapsibleTrigger>
      </h2>
      {/* The list slides open and shut; the panel around it grows and shrinks along with it.
          The gap sits inside, so it folds away too instead of snapping. */}
      <CollapsibleContent className="h-(--collapsible-panel-height) overflow-hidden transition-[height] duration-300 ease-out data-starting-style:h-0 data-ending-style:h-0 motion-reduce:transition-none">
        <div className="pt-2">{children}</div>
      </CollapsibleContent>
    </Collapsible>
  );
}

/** Files that open in the viewer: PDFs and Markdown readings inline, others to download. */
function FileList({
  labelledBy,
  files,
  detail,
}: {
  labelledBy: string;
  files: SavedFile[];
  detail: (file: SavedFile) => string;
}) {
  const openFile = useFileViewer();
  return (
    <ul aria-labelledby={labelledBy} className="flex flex-col">
      {files.map((file) => {
        const name = fileName(file.path);
        return (
          <li key={file.path} className="border-b border-border last:border-b-0">
            <button
              type="button"
              onClick={() => openFile({ path: file.path })}
              className="group flex w-full items-start gap-2 py-2.5 text-left"
            >
              <span className="flex min-w-0 flex-1 flex-col">
                <span
                  className="line-clamp-2 text-sm font-medium break-words group-hover:underline"
                  title={name}
                >
                  {name}
                </span>
                <span className="text-xs text-muted-foreground">{detail(file)}</span>
              </span>
              <EyeIcon
                className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                aria-hidden="true"
              />
              <span className="sr-only">Open {name}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

export function MaterialsPanel({
  plan,
  courseId,
  syllabusFiles,
  readingFiles,
  onPlan,
  onUploaded,
}: MaterialsPanelProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [step, setStep] = useState<"idle" | "uploading" | "matching">("idle");
  const [booksOpen, setBooksOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  const update = async (action: () => Promise<PlanView>) => {
    if (busy) return;
    setBusy(true);
    try {
      onPlan(await action());
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  // A new reading is matched to the lectures straight away; earlier decisions stay.
  const add = async (files: File[]) => {
    if (files.length === 0) return;
    setStep("uploading");
    try {
      await uploadFiles("reading", files, courseId);
      onUploaded();
      setStep("matching");
      onPlan(await autoMatch(plan.course));
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setStep("idle");
    }
  };

  return (
    <aside
      aria-label="Course materials"
      className="flex min-w-0 flex-col gap-4 rounded-xl bg-muted p-4 lg:min-h-48"
    >
      {/* The panel is as tall as its lists, up to the window; past that the lists scroll inside
          and the buttons stay below them. The viewport sizes to its content (not 100% of the
          area) so a folded list leaves no gap. */}
      <ScrollArea className="-mx-4 flex min-h-0 flex-col *:data-[slot=scroll-area-viewport]:h-auto *:data-[slot=scroll-area-viewport]:min-h-0 *:data-[slot=scroll-area-viewport]:flex-auto">
        <div className="flex flex-col gap-4 px-4">
          {syllabusFiles.length > 0 && (
            <div className="border-b pb-4">
              <PanelSection id="syllabus-title" title="Syllabus" count={syllabusFiles.length}>
                <FileList
                  labelledBy="syllabus-title"
                  files={syllabusFiles}
                  detail={(file) =>
                    `${formatSize(file.size)}${file.path === plan.primary ? ", read into the lectures" : ""}`
                  }
                />
              </PanelSection>
            </div>
          )}

          <PanelSection id="materials-title" title="Materials" count={readingFiles.length}>
            {readingFiles.length > 0 ? (
              <FileList
                labelledBy="materials-title"
                files={readingFiles}
                detail={(file) => {
                  const uses = lecturesUsing(plan, file.path);
                  return `${formatSize(file.size)}, ${uses === 0 ? "not used yet" : `${uses} ${uses === 1 ? "lecture" : "lectures"}`}`;
                }}
              />
            ) : (
              <p className="text-sm text-muted-foreground">
                No readings yet. Add the books or papers the syllabus cites.
              </p>
            )}
          </PanelSection>

          {plan.unassigned.length > 0 && (
            <div className="flex flex-col gap-2 border-t pt-4">
              <div className="flex items-center gap-2 text-sm font-medium">
                <InboxIcon className="size-4" aria-hidden="true" />
                Unassigned
              </div>
              <p className="text-sm text-muted-foreground">
                Attached to lectures that are no longer in the syllabus. Add them to a lecture from
                its Add material button.
              </p>
              <ItemGroup className="gap-2">
                {plan.unassigned.map((file) => (
                  <FileRow
                    key={file.path}
                    file={file}
                    label="Dismiss"
                    onRemove={() => update(() => dismissUnassigned(plan.course, file.path))}
                  />
                ))}
              </ItemGroup>
            </div>
          )}
        </div>
      </ScrollArea>

      <div className="flex flex-col gap-2">
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".pdf,.doc,.docx,.ppt,.pptx"
          className="sr-only"
          tabIndex={-1}
          aria-hidden="true"
          onChange={(event) => {
            add(Array.from(event.target.files ?? []));
            event.target.value = "";
          }}
        />
        <Button
          variant="outline"
          disabled={step !== "idle"}
          onClick={() => inputRef.current?.click()}
        >
          {step === "idle" ? <UploadIcon /> : <Spinner />}
          {step === "uploading"
            ? "Uploading…"
            : step === "matching"
              ? "Matching to lectures…"
              : "Add readings"}
        </Button>
        {plan.books.length > 0 && (
          <Button variant="ghost" onClick={() => setBooksOpen(true)}>
            <BookOpenIcon />
            Match books to files
          </Button>
        )}
      </div>

      <Dialog open={booksOpen} onOpenChange={setBooksOpen}>
        <DialogContent className="sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle>Match books to files</DialogTitle>
            <DialogDescription>
              Which uploaded file holds each book the syllabus cites. After a change, match the
              readings again; excerpts you already decided on stay.
            </DialogDescription>
          </DialogHeader>
          <BooksPanel plan={plan} readingFiles={readingFiles} update={update} />
          <div className="flex justify-end">
            <Button
              disabled={busy || step !== "idle"}
              onClick={async () => {
                setStep("matching");
                await update(() => autoMatch(plan.course));
                setStep("idle");
              }}
            >
              {step === "matching" && <Spinner />}
              {step === "matching" ? "Matching…" : "Match readings again"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </aside>
  );
}
