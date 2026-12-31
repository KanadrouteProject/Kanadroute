import { useEffect, useRef } from 'react'
import { CheckCircle2Icon, XCircleIcon, XIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { Spinner } from '@/components/ui/spinner'
import type { TaskDTO } from '@/types'

function TaskProgressToastCard({
  task,
  onClose,
}: {
  task: TaskDTO
  onClose: () => void
}) {
  const pct = task.total > 0 ? Math.round((task.done / task.total) * 100) : 100

  return (
    <div className="flex w-full flex-col gap-2.5 rounded-(--border-radius,var(--radius)) border bg-popover p-3.5 text-popover-foreground shadow-md">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2 text-sm font-medium">
          {task.status === 'running' ? (
            <Spinner className="shrink-0" />
          ) : task.status === 'completed' ? (
            <CheckCircle2Icon className="size-4 shrink-0 text-success" />
          ) : (
            <XCircleIcon className="size-4 shrink-0 text-destructive" />
          )}
          <span className="truncate">{task.title}</span>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          onClick={onClose}
          aria-label="关闭任务卡片"
          className="shrink-0"
        >
          <XIcon />
        </Button>
      </div>
      <Progress value={pct} className="h-1.5" />
      <div className="flex items-center justify-between text-xs text-muted-foreground tabular-nums">
        <span>
          {task.done} / {task.total}
        </span>
        <div className="flex items-center gap-1.5">
          <Badge variant="success">成功 {task.succeeded}</Badge>
          {task.failed > 0 && <Badge variant="destructive">失败 {task.failed}</Badge>}
        </div>
      </div>
    </div>
  )
}

export function TaskProgressCard({
  taskId,
  onClose,
}: {
  taskId: string | null
  onClose: () => void
}) {
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  useEffect(() => {
    if (!taskId) return

    const toastId = `task-progress-${taskId}`
    let dismissTimer: number | null = null
    let closedByUser = false

    const handleClose = () => {
      closedByUser = true
      if (dismissTimer !== null) {
        window.clearTimeout(dismissTimer)
        dismissTimer = null
      }
      toast.dismiss(toastId)
      onCloseRef.current()
    }

    const es = new EventSource(`/api/tasks/${taskId}/events`, { withCredentials: true })
    es.onmessage = (ev) => {
      try {
        const parsed = JSON.parse(ev.data) as TaskDTO
        const isRunning = parsed.status === 'running'
        toast.custom(
          () => <TaskProgressToastCard task={parsed} onClose={handleClose} />,
          {
            id: toastId,
            duration: isRunning ? Number.POSITIVE_INFINITY : 4000,
          },
        )
        if (!isRunning) {
          es.close()
          if (!closedByUser) {
            dismissTimer = window.setTimeout(() => {
              dismissTimer = null
              onCloseRef.current()
            }, 4100)
          }
        }
      } catch {
        // ignore malformed chunk
      }
    }
    es.onerror = () => {
      es.close()
    }

    return () => {
      es.close()
      if (dismissTimer !== null) {
        window.clearTimeout(dismissTimer)
      }
      toast.dismiss(toastId)
    }
  }, [taskId])

  return null
}
