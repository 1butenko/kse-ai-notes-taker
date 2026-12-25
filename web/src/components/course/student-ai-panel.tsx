"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { BotIcon, CopyIcon, EyeOffIcon, PauseIcon, PlayIcon } from "lucide-react";
import { toast } from "sonner";
import { cn } from "cn";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import {
  ApiError,
  getStudentAI,
  saveStudentAI,
  type FileView,
  type PlanView,
  type StudentAIAccess,
  type StudentAIUpdate,
} from "@/lib/api";

// A block of its own under the materials panel, drawn like the scheduled notes.
const BLOCK = "flex min-w-0 shrink-0 flex-col gap-4 rounded-xl bg-muted p-4";

const PAUSES = [
  { label: "3 hours", value: "3" },
  { label: "1 day", value: "24" },
  { label: "3 days", value: "72" },
  { label: "1 week", value: "168" },
];

function errorMessage(err: unknown) {
  return err instanceof ApiError ? err.message : "Couldn't reach the server.";
}

function fileName(file: FileView) {
  if (file.excerpt) return `${file.excerpt.book.split("/").pop()} — ${file.excerpt.label}`;
  return file.path.split("/").pop() ?? file.path;
}

/** The teacher's switch for the KSE Courses MCP: students' Claude reads this course. */
export function StudentAIPanel({ plan }: { plan: PlanView }) {
  const course = plan.course;
  const [access, setAccess] = useState<StudentAIAccess | null>(null);
  const [saving, setSaving] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let live = true;
    getStudentAI(course)
      .then((value) => live && setAccess(value))
      .catch((err) => live && toast.error(errorMessage(err)));
    return () => {
      live = false;
    };
  }, [course]);

  const save = useCallback(
    async (change: Partial<StudentAIUpdate>) => {
      if (!access) return;
      setSaving(true);
      try {
        setAccess(
          await saveStudentAI(course, {
            enabled: access.enabled,
            paused_until: access.paused_until,
            excluded: access.excluded,
            ...change,
          }),
        );
      } catch (err) {
        toast.error(errorMessage(err));
      } finally {
        setSaving(false);
      }
    },
    [access, course],
  );

  const excluded = useMemo(() => new Set(access?.excluded ?? []), [access]);

  if (!access) {
    return (
      <aside aria-label="Claude for students" className={BLOCK}>
        <Skeleton className="h-5 w-40" />
        <Skeleton className="h-4 w-full" />
      </aside>
    );
  }

  const paused = access.paused_until && new Date(access.paused_until) > new Date();
  const toggle = (id: string, hide: boolean) => {
    const next = new Set(excluded);
    if (hide) next.add(id);
    else next.delete(id);
    save({ excluded: [...next] });
  };

  return (
    <aside aria-labelledby="student-ai-title" className={BLOCK}>
      <Field orientation="horizontal">
        <FieldContent>
          <FieldLabel htmlFor="student-ai-enabled" id="student-ai-title" className="text-base">
            <BotIcon aria-hidden="true" />
            Claude for students
          </FieldLabel>
          <FieldDescription>
            Enrolled students can read this course&apos;s materials and notes from their own
            Claude. Never quizzes, grades or other students.
          </FieldDescription>
        </FieldContent>
        <Switch
          id="student-ai-enabled"
          checked={access.enabled}
          disabled={saving}
          onCheckedChange={(checked) => save({ enabled: checked, paused_until: null })}
        />
      </Field>

      {access.enabled && (
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            {paused ? (
              <Badge variant="secondary">
                Paused until {new Date(access.paused_until!).toLocaleString()}
              </Badge>
            ) : (
              <Badge>Open to students</Badge>
            )}
            {excluded.size > 0 && <Badge variant="outline">{excluded.size} hidden</Badge>}
            <span className="text-sm text-muted-foreground">
              {access.usage.students} students · {access.usage.calls} requests in{" "}
              {access.usage.days} days
            </span>
          </div>

          <InputGroup>
            <InputGroupInput readOnly value={access.mcp_url} aria-label="Connector URL" />
            <InputGroupAddon align="inline-end">
              <InputGroupButton
                aria-label="Copy the connector URL"
                onClick={() =>
                  navigator.clipboard
                    .writeText(access.mcp_url)
                    .then(() => toast.success("Connector URL copied"))
                }
              >
                <CopyIcon />
              </InputGroupButton>
            </InputGroupAddon>
          </InputGroup>

          <div className="flex flex-wrap gap-2">
            {paused ? (
              <Button variant="outline" disabled={saving} onClick={() => save({ paused_until: null })}>
                <PlayIcon data-icon="inline-start" />
                Resume
              </Button>
            ) : (
              <Select
                items={PAUSES}
                value={null}
                onValueChange={(hours) =>
                  hours &&
                  save({
                    paused_until: new Date(Date.now() + Number(hours) * 3_600_000).toISOString(),
                  })
                }
              >
                <SelectTrigger aria-label="Pause for an exam" disabled={saving}>
                  <PauseIcon aria-hidden="true" />
                  <SelectValue placeholder="Pause (exam)" />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {PAUSES.map((pause) => (
                      <SelectItem key={pause.value} value={pause.value}>
                        {pause.label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            )}
            <Button variant="outline" onClick={() => setOpen(true)}>
              <EyeOffIcon data-icon="inline-start" />
              Hide materials
            </Button>
          </div>
        </div>
      )}

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="flex max-h-[calc(100dvh-2rem)] flex-col gap-0 p-0 sm:max-w-xl">
          <DialogHeader className="border-b p-4 pr-12">
            <DialogTitle>Hide from students</DialogTitle>
            <DialogDescription>
              Checked lectures and files are not given to students&apos; Claude, for example answer
              keys or solutions. You still see them.
            </DialogDescription>
          </DialogHeader>
          <ScrollArea className="min-h-0 flex-1">
            <FieldGroup className="p-4">
              {plan.sessions.map((session) => {
                const lecture = `lecture:${session.id}`;
                const whole = excluded.has(lecture);
                return (
                  <FieldSet key={session.id}>
                    <FieldLegend variant="label">
                      {session.session.label}
                      {session.session.topic ? `: ${session.session.topic}` : ""}
                    </FieldLegend>
                    <Field orientation="horizontal">
                      <Checkbox
                        id={`hide-${session.id}`}
                        checked={whole}
                        disabled={saving}
                        onCheckedChange={(checked) => toggle(lecture, checked === true)}
                      />
                      <FieldLabel htmlFor={`hide-${session.id}`} className="font-normal">
                        The whole lecture
                      </FieldLabel>
                    </Field>
                    {session.files.map((file) => (
                      <Field
                        key={file.path}
                        orientation="horizontal"
                        data-disabled={whole || undefined}
                        className={cn(whole && "opacity-60")}
                      >
                        <Checkbox
                          id={`hide-${session.id}-${file.path}`}
                          checked={whole || excluded.has(file.path)}
                          disabled={saving || whole}
                          onCheckedChange={(checked) => toggle(file.path, checked === true)}
                        />
                        <FieldLabel
                          htmlFor={`hide-${session.id}-${file.path}`}
                          className="min-w-0 font-normal"
                        >
                          <span className="truncate">{fileName(file)}</span>
                        </FieldLabel>
                      </Field>
                    ))}
                  </FieldSet>
                );
              })}
              {plan.unassigned.length > 0 && (
                <FieldSet>
                  <FieldLegend variant="label">Other materials</FieldLegend>
                  {plan.unassigned.map((file) => (
                    <Field key={file.path} orientation="horizontal">
                      <Checkbox
                        id={`hide-other-${file.path}`}
                        checked={excluded.has(file.path)}
                        disabled={saving}
                        onCheckedChange={(checked) => toggle(file.path, checked === true)}
                      />
                      <FieldLabel htmlFor={`hide-other-${file.path}`} className="min-w-0 font-normal">
                        <span className="truncate">{fileName(file)}</span>
                      </FieldLabel>
                    </Field>
                  ))}
                </FieldSet>
              )}
            </FieldGroup>
          </ScrollArea>
          <DialogFooter className="m-0">
            <DialogClose render={<Button />}>Done</DialogClose>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </aside>
  );
}
