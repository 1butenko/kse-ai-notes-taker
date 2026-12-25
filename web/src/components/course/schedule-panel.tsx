"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CalendarClockIcon,
  CalendarDaysIcon,
  CircleAlertIcon,
  RefreshCwIcon,
} from "lucide-react";
import { toast } from "sonner";
import { cn } from "cn";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Calendar } from "@/components/ui/calendar";
import { Card, CardContent, CardFooter } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSet,
} from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemTitle,
} from "@/components/ui/item";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  ApiError,
  authorizeHub,
  getHubCourses,
  getSchedule,
  refreshSchedule,
  saveSchedule,
  type CourseSchedule,
  type PlanView,
  type ScheduleMode,
  type ScheduledGeneration,
  type ScheduleSettings,
} from "@/lib/api";

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const WEEKDAY_ITEMS = WEEKDAYS.map((label, index) => ({ label, value: String(index) }));
const UPCOMING = 5;
// A block of its own under the materials panel, drawn like it.
const BLOCK = "flex min-w-0 flex-col gap-4 rounded-xl bg-muted p-4";

const STATUS: Record<
  ScheduledGeneration["status"],
  { label: string; variant: "secondary" | "outline" | "destructive" | "default" }
> = {
  pending: { label: "Planned", variant: "outline" },
  started: { label: "Writing", variant: "secondary" },
  done: { label: "Written", variant: "secondary" },
  skipped: { label: "Skipped", variant: "outline" },
  failed: { label: "Failed", variant: "destructive" },
};

const MODES: Record<ScheduleMode, string> = {
  after_lecture: "After each lecture",
  weekly: "Weekly",
  daily: "Daily",
};
const MODE_HINTS: Record<ScheduleMode, string> = {
  after_lecture: "When a lecture ends, the next lecture's notes are written.",
  weekly: "Once a week, the notes for next week's lectures are written.",
  daily: "Each lecture's notes are written the day before it.",
};

/** KSE Hub signs teachers in with their KSE Google account. */
function HubButton({ onClick }: { onClick: () => void }) {
  return (
    <Field>
      <FieldDescription>Lecture dates come from your KSE Hub timetable.</FieldDescription>
      <Button variant="outline" className="w-full" onClick={onClick}>
        Continue with Google
      </Button>
    </Field>
  );
}

/** The time of day a scheduled run starts, saved when the field loses focus. */
function TimeField({
  settings,
  disabled,
  save,
}: {
  settings: ScheduleSettings;
  disabled: boolean;
  save: (change: Partial<ScheduleSettings>) => void;
}) {
  return (
    <Field>
      <FieldLabel htmlFor="schedule-time">At</FieldLabel>
      <Input
        id="schedule-time"
        type="time"
        className="h-8"
        defaultValue={settings.run_at.slice(0, 5)}
        key={settings.run_at}
        disabled={disabled}
        onBlur={(event) => {
          const value = event.target.value;
          if (value && `${value}:00` !== settings.run_at) save({ run_at: `${value}:00` });
        }}
      />
    </Field>
  );
}

function errorMessage(err: unknown) {
  return err instanceof ApiError ? err.message : "Couldn't reach the server.";
}

function formatter(timeZone: string, options: Intl.DateTimeFormatOptions) {
  return new Intl.DateTimeFormat(undefined, { timeZone, ...options });
}

/** Scheduled generation: the course's lectures from KSE Hub and the notes written for them on a
 * schedule. A small block under the materials panel (switch, summary); its calendar, KSE Hub
 * sign-in and options open in a dialog. */
export function SchedulePanel({ plan }: { plan: PlanView }) {
  const course = plan.course;
  const [schedule, setSchedule] = useState<CourseSchedule | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [saving, setSaving] = useState(false);
  const [hubCourses, setHubCourses] = useState<string[]>([]);
  const [shownMonth, setShownMonth] = useState<Date | undefined>(undefined);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let live = true;
    getSchedule(course)
      .then((found) => live && setSchedule(found))
      .catch(() => live && setUnavailable(true));
    return () => {
      live = false;
    };
  }, [course]);

  const settings = schedule?.settings;
  const connected = schedule?.hub_connected ?? false;
  const enabled = settings?.enabled ?? false;

  // The teacher picks this course among their Hub courses when its name was not guessed.
  useEffect(() => {
    if (!enabled || !connected) return;
    let live = true;
    getHubCourses()
      .then((names) => live && setHubCourses(names))
      .catch(() => live && setHubCourses([]));
    return () => {
      live = false;
    };
  }, [enabled, connected]);

  const save = useCallback(
    async (change: Partial<ScheduleSettings>) => {
      if (!settings) return;
      setSaving(true);
      try {
        setSchedule(await saveSchedule(course, { ...settings, ...change }));
      } catch (err) {
        toast.error(errorMessage(err));
      } finally {
        setSaving(false);
      }
    },
    [course, settings],
  );

  const connect = async () => {
    try {
      const { url } = await authorizeHub();
      sessionStorage.setItem("hub-return", window.location.pathname);
      window.location.href = url;
    } catch (err) {
      toast.error(errorMessage(err));
    }
  };

  const refresh = async () => {
    setSaving(true);
    try {
      setSchedule(await refreshSchedule(course));
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const labels = useMemo(() => {
    const map = new Map<string, string>();
    plan.sessions.forEach((entry, index) => {
      const number = entry.session.number ?? index + 1;
      map.set(entry.id, `Lecture ${number}${entry.session.topic ? `: ${entry.session.topic}` : ""}`);
    });
    return map;
  }, [plan.sessions]);

  if (unavailable) return null;
  if (!schedule || !settings) {
    return (
      <aside aria-label="Scheduled notes" className={BLOCK}>
        <Skeleton className="h-5 w-40" />
        <Skeleton className="h-4 w-full" />
      </aside>
    );
  }

  const zone = settings.timezone;
  const day = formatter(zone, { weekday: "short", day: "numeric", month: "short" });
  const dayTime = formatter(zone, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
  // The calendar's days are dates in the course's time zone: they are matched by that date
  // (yyyy-mm-dd), as a plain Date would be compared in the browser's own zone.
  const dayKey = formatter(zone, { year: "numeric", month: "2-digit", day: "2-digit" });
  const keyOf = (value: Date | string) => dayKey.format(new Date(value));
  const lectureKeys = new Set(schedule.lectures.map((lecture) => keyOf(lecture.starts_at)));
  const generationKeys = new Set(
    schedule.generations
      .filter((g) => g.status === "pending" || g.status === "started")
      .map((g) => keyOf(g.due_at)),
  );
  const upcoming = schedule.generations
    .filter((g) => g.status !== "done")
    .slice(0, UPCOMING);
  const next = schedule.generations.find((g) => g.status === "pending");
  // Open on the month of the next lecture to be written (a late generation is due "now").
  const nextLecture =
    schedule.lectures.find((lecture) => lecture.session_id === next?.session_id) ??
    schedule.lectures[0];
  const month = nextLecture ? new Date(nextLecture.starts_at) : undefined;

  return (
    <aside aria-labelledby="schedule-title" className={cn(BLOCK, "shrink-0")}>
      <Field orientation="horizontal">
        <FieldContent>
          <FieldLabel htmlFor="schedule-enabled" id="schedule-title" className="text-base">
            <CalendarClockIcon aria-hidden="true" />
            Scheduled notes
          </FieldLabel>
        </FieldContent>
        <Switch
          id="schedule-enabled"
          checked={enabled}
          disabled={saving}
          onCheckedChange={(checked) => {
            save({ enabled: checked });
            // Turning it on opens the schedule to set it up.
            setOpen(checked);
          }}
        />
      </Field>

      {enabled && (
        <div className="flex flex-col gap-3">
          <p className="text-sm text-muted-foreground">
            {MODES[settings.mode]}
            {next ? ` · next ${dayTime.format(new Date(next.due_at))}` : ""}
            {!connected ? " · KSE Hub not connected" : ""}
          </p>
          <Button variant="outline" onClick={() => setOpen(true)}>
            <CalendarDaysIcon data-icon="inline-start" />
            Open schedule
          </Button>
        </div>
      )}

      {/* The calendar, KSE Hub sign-in and options open in a dialog: the calendar on the left,
          the options and upcoming notes on the right (stacked on narrow screens). */}
      <Dialog open={open && enabled} onOpenChange={setOpen}>
        <DialogContent className="flex max-h-[calc(100dvh-2rem)] flex-col gap-0 p-0 sm:max-w-3xl">
          <DialogHeader className="border-b p-4 pr-12">
            <DialogTitle className="flex items-center gap-2">
              <CalendarClockIcon aria-hidden="true" />
              Scheduled notes
            </DialogTitle>
            <DialogDescription>
              {connected
                ? `${MODES[settings.mode]}${next ? ` · next ${dayTime.format(new Date(next.due_at))}` : ""}`
                : "Connect KSE Hub so lecture notes are written on your timetable."}
            </DialogDescription>
          </DialogHeader>

          <ScrollArea className="flex min-h-0 flex-1 flex-col overflow-hidden *:data-[slot=scroll-area-viewport]:h-auto *:data-[slot=scroll-area-viewport]:min-h-0 *:data-[slot=scroll-area-viewport]:flex-auto">
            <div className="flex flex-col gap-4 p-4">
              {schedule.error && connected && (
                <Alert variant="destructive">
                  <CircleAlertIcon />
                  <AlertTitle>Couldn&apos;t read your lectures</AlertTitle>
                  <AlertDescription>{schedule.error}</AlertDescription>
                </Alert>
              )}
              {schedule.unmatched_sessions.length > 0 && (
                <Alert>
                  <CircleAlertIcon />
                  <AlertTitle>
                    {schedule.unmatched_sessions.length} lecture
                    {schedule.unmatched_sessions.length === 1 ? " has" : "s have"} no date
                  </AlertTitle>
                  <AlertDescription>
                    KSE Hub lists fewer lectures than the syllabus. Write their notes by hand.
                  </AlertDescription>
                </Alert>
              )}

              <div className="grid gap-6 md:grid-cols-[auto_minmax(0,1fr)]">
                {/* Left: the timetable at a glance. */}
                <Card size="sm" className="self-start">
                  <CardContent className="flex flex-col items-center gap-3">
                    <Calendar
                      timeZone={zone}
                      month={shownMonth ?? month}
                      onMonthChange={setShownMonth}
                      fixedWeeks
                      weekStartsOn={1}
                      className="p-0"
                      modifiers={{
                        lecture: (day: Date) => lectureKeys.has(keyOf(day)),
                        generation: (day: Date) => generationKeys.has(keyOf(day)),
                      }}
                      modifiersClassNames={{
                        lecture:
                          "[&>button]:font-semibold [&>button]:underline [&>button]:underline-offset-4",
                        generation:
                          "[&>button]:bg-primary [&>button]:text-primary-foreground [&>button]:rounded-(--cell-radius)",
                      }}
                    />
                    <div className="flex flex-wrap justify-center gap-1.5">
                      <Badge variant="outline" className="underline underline-offset-4">
                        Lecture
                      </Badge>
                      <Badge>Notes written</Badge>
                    </div>
                  </CardContent>
                  {connected && (
                    <CardFooter className="justify-between gap-2 border-t">
                      <span className="text-xs text-muted-foreground">
                        {schedule.refreshed_at
                          ? `Read ${day.format(new Date(schedule.refreshed_at))}`
                          : "Lectures not read yet"}
                      </span>
                      <Button size="sm" variant="ghost" disabled={saving} onClick={refresh}>
                        {saving ? (
                          <Spinner data-icon="inline-start" />
                        ) : (
                          <RefreshCwIcon data-icon="inline-start" />
                        )}
                        Refresh
                      </Button>
                    </CardFooter>
                  )}
                </Card>

                {/* Right: when notes are written, then what is coming up. */}
                <div className="flex min-w-0 flex-col gap-6">
                  <FieldGroup>
                    <FieldSet>
                      <FieldLegend variant="label">When notes are written</FieldLegend>
                      <ToggleGroup
                        variant="outline"
                        spacing={0}
                        className="w-full"
                        value={[settings.mode]}
                        disabled={saving}
                        onValueChange={(value) => {
                          const mode = value[0] as ScheduleMode | undefined;
                          if (mode && mode !== settings.mode) save({ mode });
                        }}
                      >
                        {(Object.keys(MODES) as ScheduleMode[]).map((mode) => (
                          <ToggleGroupItem key={mode} value={mode} className="flex-1">
                            {MODES[mode]}
                          </ToggleGroupItem>
                        ))}
                      </ToggleGroup>
                      <FieldDescription>{MODE_HINTS[settings.mode]}</FieldDescription>
                    </FieldSet>

                    {settings.mode === "weekly" && (
                      <div className="grid grid-cols-[minmax(0,1fr)_7rem] gap-3">
                        <Field>
                          <FieldLabel htmlFor="schedule-weekday">On</FieldLabel>
                          <Select
                            items={WEEKDAY_ITEMS}
                            value={String(settings.weekday)}
                            disabled={saving}
                            onValueChange={(value) =>
                              value !== null && save({ weekday: Number(value) })
                            }
                          >
                            <SelectTrigger id="schedule-weekday" size="sm" className="w-full">
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectGroup>
                                {WEEKDAY_ITEMS.map((item) => (
                                  <SelectItem key={item.value} value={item.value}>
                                    {item.label}
                                  </SelectItem>
                                ))}
                              </SelectGroup>
                            </SelectContent>
                          </Select>
                        </Field>
                        <TimeField settings={settings} disabled={saving} save={save} />
                      </div>
                    )}
                    {settings.mode === "daily" && (
                      <TimeField settings={settings} disabled={saving} save={save} />
                    )}

                    {connected && hubCourses.length > 0 && (
                      <Field>
                        <FieldLabel htmlFor="schedule-hub-course">Course in KSE Hub</FieldLabel>
                        <Select
                          items={hubCourses.map((name) => ({ label: name, value: name }))}
                          value={settings.hub_course}
                          disabled={saving}
                          onValueChange={(value) => value && save({ hub_course: value })}
                        >
                          <SelectTrigger id="schedule-hub-course" size="sm" className="w-full">
                            <SelectValue placeholder="Pick a course" />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectGroup>
                              {hubCourses.map((name) => (
                                <SelectItem key={name} value={name}>
                                  {name}
                                </SelectItem>
                              ))}
                            </SelectGroup>
                          </SelectContent>
                        </Select>
                      </Field>
                    )}

                    {!connected && <HubButton onClick={connect} />}
                  </FieldGroup>

                  <Separator />

                  <section aria-labelledby="schedule-upcoming" className="flex flex-col gap-2">
                    <h3 id="schedule-upcoming" className="text-sm font-medium">
                      Upcoming
                    </h3>
                    {upcoming.length > 0 ? (
                      <ItemGroup>
                        {upcoming.map((generation) => {
                          const status = STATUS[generation.status];
                          const badge = <Badge variant={status.variant}>{status.label}</Badge>;
                          return (
                            <Item key={generation.id} size="xs" variant="muted">
                              <ItemContent className="min-w-0">
                                <ItemTitle className="w-full truncate">
                                  {labels.get(generation.session_id) ?? "Lecture"}
                                </ItemTitle>
                                <ItemDescription>
                                  {dayTime.format(new Date(generation.due_at))}
                                </ItemDescription>
                              </ItemContent>
                              <ItemActions>
                                {generation.reason ? (
                                  <Tooltip>
                                    <TooltipTrigger render={<span />}>{badge}</TooltipTrigger>
                                    <TooltipContent>{generation.reason}</TooltipContent>
                                  </Tooltip>
                                ) : (
                                  badge
                                )}
                              </ItemActions>
                            </Item>
                          );
                        })}
                      </ItemGroup>
                    ) : (
                      <p className="text-sm text-muted-foreground">
                        {connected && !schedule.error
                          ? "No upcoming lectures to write."
                          : "Lectures appear here once KSE Hub is connected."}
                      </p>
                    )}
                  </section>
                </div>
              </div>
            </div>
          </ScrollArea>

          <DialogFooter className="m-0 items-center sm:justify-between">
            <Field orientation="horizontal" className="w-auto">
              <Checkbox
                id="schedule-notify"
                checked={settings.notify}
                disabled={saving}
                onCheckedChange={(checked) => save({ notify: checked === true })}
              />
              <FieldLabel htmlFor="schedule-notify" className="font-normal">
                Notify me when notes are written
              </FieldLabel>
            </Field>
            <DialogClose render={<Button />}>Done</DialogClose>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </aside>
  );
}
