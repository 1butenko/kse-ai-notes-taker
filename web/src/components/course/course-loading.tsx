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

/** The Notes section while it loads: its heading as a text placeholder over a spinner. */
export function NotesLoading() {
  return (
    <div className={`flex flex-col gap-3 ${LOADING_FADE}`}>
      <Skeleton className="h-7 w-24" />
      <div className="flex h-72 items-center justify-center rounded-xl border">
        <Spinner className="size-6 text-muted-foreground" />
      </div>
    </div>
  );
}

/** The materials panel while it loads. */
export function MaterialsSkeleton() {
  return <Skeleton className={`h-72 rounded-xl lg:h-full ${LOADING_FADE}`} />;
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
