import type { ReactNode } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";

/** Placeholders fade in only when loading takes a moment, so a quick load (or a fresh course
 * going straight to the agent's console) doesn't flash them. */
export const LOADING_FADE = "animate-in fade-in duration-500 delay-300 fill-mode-backwards";

/** The course page's two columns: notes on the left, the materials panel on the right. */
export function courseGrid(withPanel: boolean) {
  return `grid grid-cols-[minmax(0,1fr)] gap-8 lg:min-h-0 lg:flex-1 lg:grid-rows-[minmax(0,1fr)] ${withPanel ? "lg:grid-cols-[minmax(0,1fr)_20rem]" : ""}`;
}

/** The Notes section while it loads: its heading as a text placeholder over a spinner. On wide
 * screens the box reaches down to the bottom of the window. */
export function NotesLoading() {
  return (
    <div className={`flex flex-col gap-3 lg:min-h-0 lg:flex-1 ${LOADING_FADE}`}>
      <Skeleton className="h-7 w-24" />
      <div className="flex h-72 items-center justify-center rounded-xl border lg:h-auto lg:min-h-72 lg:flex-1">
        <Spinner className="size-6 text-muted-foreground" />
      </div>
    </div>
  );
}

/** A grey block of the right column, as the materials and schedule panels draw it. */
const BLOCK = "flex min-w-0 flex-col gap-4 rounded-xl bg-muted p-4";
/** Placeholder bars inside a grey block, which a muted skeleton would vanish into. */
const BAR = "bg-background";

/** A folded panel section while it loads: its heading and count. */
function SectionSkeleton({ title }: { title: string }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <Skeleton className={`h-5 ${title} ${BAR}`} />
      <Skeleton className={`h-4 w-4 ${BAR}`} />
    </div>
  );
}

/** The right column while it loads: the NotebookLM button, the materials panel (syllabus,
 * materials, its button) and the scheduled notes, each as a block of its own. */
export function MaterialsSkeleton() {
  return (
    <div aria-hidden="true" className={`flex min-w-0 flex-col gap-4 lg:self-start ${LOADING_FADE}`}>
      {/* As tall as NotebookLMButton: 0.875rem padding twice, a 17px line and its border. */}
      <Skeleton className="h-[47px] w-full shrink-0 rounded-xl" />
      <div className={BLOCK}>
        <div className="border-b pb-4">
          <SectionSkeleton title="w-20" />
        </div>
        <SectionSkeleton title="w-24" />
        <Skeleton className={`h-9 w-full ${BAR}`} />
      </div>
      <div className={BLOCK}>
        <Skeleton className={`h-5 w-40 ${BAR}`} />
        <Skeleton className={`h-4 w-full ${BAR}`} />
      </div>
    </div>
  );
}

/** The whole course page before its name is known. */
export function CourseSkeleton({ back }: { back: ReactNode }) {
  return (
    <div className={courseGrid(true)}>
      <div className="flex min-w-0 flex-col">
        <div className="flex flex-col gap-6 pb-6">
          {back}
          <div className={`flex flex-col gap-1 ${LOADING_FADE}`}>
            <Skeleton className="h-9 w-3/4" />
            <Skeleton className="h-6 w-24" />
          </div>
        </div>
        <NotesLoading />
      </div>
      <MaterialsSkeleton />
    </div>
  );
}
