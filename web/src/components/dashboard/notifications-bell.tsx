"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  BellIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  CircleSlashIcon,
  LinkIcon,
  UploadIcon,
} from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import {
  Item,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemTitle,
} from "@/components/ui/item";
import {
  Popover,
  PopoverContent,
  PopoverHeader,
  PopoverTitle,
  PopoverTrigger,
} from "@/components/ui/popover";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  getNotifications,
  lecturePath,
  markNotificationsRead,
  NOTIFICATIONS_REFRESH,
  visualNotesPath,
  type AppNotification,
} from "@/lib/api";

const POLL_MS = 60_000;
// On the first load, unread notifications this new still get a toast: one the API added just
// before the page loaded, such as "NotebookLM connected" on the way back from Google.
const FRESH_MS = 20_000;

const ICONS = {
  notes_ready: CircleCheckIcon,
  notes_failed: CircleAlertIcon,
  skipped: CircleSlashIcon,
  notebook_connected: LinkIcon,
  notebook_import_started: UploadIcon,
  notebook_imported: CircleCheckIcon,
  notebook_import_failed: CircleAlertIcon,
};

function toastFor(item: AppNotification) {
  const show = item.kind.endsWith("failed") ? toast.error : toast;
  show(item.title, item.detail ? { description: item.detail } : undefined);
}

function href(notification: AppNotification) {
  if (!notification.course_key) return "/";
  if (!notification.session_id) return `/courses/${encodeURIComponent(notification.course_key)}`;
  return notification.kind === "notes_ready"
    ? visualNotesPath(notification.course_key, notification.session_id)
    : lecturePath(notification.course_key, notification.session_id);
}

/** In-app notifications: scheduled notes written, failed or skipped (app/schedule.py) and the
 * NotebookLM import's steps (app/notebooklm.py). Polled once a minute and on
 * `refreshNotifications()`; a new one also shows a toast. */
export function NotificationsBell() {
  const [items, setItems] = useState<AppNotification[]>([]);
  const seen = useRef<Set<string> | null>(null);

  const load = useCallback(async () => {
    try {
      const found = await getNotifications();
      // The first load toasts only what just arrived; later ones toast what is new.
      const first = seen.current === null;
      for (const item of found) {
        if (item.read_at || seen.current?.has(item.id)) continue;
        if (!first || Date.now() - new Date(item.created_at).getTime() < FRESH_MS) toastFor(item);
      }
      seen.current = new Set(found.map((item) => item.id));
      setItems(found);
    } catch {
      // No database or a blip: the bell stays as it was.
    }
  }, []);

  useEffect(() => {
    // Loaded on the next tick, not during the effect itself.
    const first = setTimeout(load, 0);
    const timer = setInterval(load, POLL_MS);
    window.addEventListener(NOTIFICATIONS_REFRESH, load);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
      window.removeEventListener(NOTIFICATIONS_REFRESH, load);
    };
  }, [load]);

  const unread = items.filter((item) => !item.read_at).length;

  const markAll = async () => {
    setItems((all) => all.map((item) => ({ ...item, read_at: item.read_at ?? "now" })));
    await markNotificationsRead().catch(() => undefined);
  };

  return (
    <Popover onOpenChange={(open) => !open && unread > 0 && markAll()}>
      <PopoverTrigger
        render={
          <Button
            variant="ghost"
            size="icon-lg"
            aria-label={unread ? `Notifications, ${unread} new` : "Notifications"}
            className="relative rounded-full"
          />
        }
      >
        <BellIcon />
        {unread > 0 && (
          <Badge className="absolute -top-0.5 -right-0.5 h-4 min-w-4 px-1 text-[10px] tabular-nums">
            {unread}
          </Badge>
        )}
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80 p-0">
        <PopoverHeader className="border-b px-4 py-3">
          <PopoverTitle>Notifications</PopoverTitle>
        </PopoverHeader>
        {items.length === 0 ? (
          <Empty className="py-8">
            <EmptyHeader>
              <EmptyTitle>Nothing yet</EmptyTitle>
              <EmptyDescription>Scheduled notes and NotebookLM imports show up here.</EmptyDescription>
            </EmptyHeader>
          </Empty>
        ) : (
          <ScrollArea
            // The cap goes on the viewport: its height is a percentage, so a capped root alone
            // lets it grow with the list and never scroll.
            className="*:data-[slot=scroll-area-viewport]:max-h-96"
          >
            <ItemGroup className="p-1">
              {items.map((item) => {
                const Icon = ICONS[item.kind];
                return (
                  <Item
                    key={item.id}
                    size="sm"
                    render={<Link href={href(item)} />}
                    className={item.read_at ? "opacity-70" : undefined}
                  >
                    <ItemMedia variant="icon">
                      <Icon />
                    </ItemMedia>
                    <ItemContent>
                      <ItemTitle>{item.title}</ItemTitle>
                      <ItemDescription>
                        {item.detail ||
                          new Date(item.created_at).toLocaleString(undefined, {
                            dateStyle: "medium",
                            timeStyle: "short",
                          })}
                      </ItemDescription>
                    </ItemContent>
                  </Item>
                );
              })}
            </ItemGroup>
          </ScrollArea>
        )}
      </PopoverContent>
    </Popover>
  );
}
