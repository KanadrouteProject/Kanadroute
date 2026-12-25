import { useEffect, useState } from 'react'
import { CheckCircle2Icon, XCircleIcon, XIcon } from 'lucide-react'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Spinner } from '@/components/ui/spinner'
import type { TaskDTO } from '@/types'

export function TaskProgressCard({
  taskId,
  onClose,
}: {
  taskId: string | null
  onClose: () => void
}) {
  const [task, setTask] = useState<TaskDTO | null>(null)

  useEffect(() => {
    if (!taskId) {
      setTask(null)
      return
    }
    const es = new EventSource(`/api/tasks/${taskId}/events`, { withCredentials: true })
    es.onmessage = (ev) => {
      try {
        const parsed = JSON.parse(ev.data) as TaskDTO
        setTask(parsed)
        if (parsed.status !== 'running') {
          es.close()
        }
      } catch {
        // ignore malformed chunk
      }
    }
    es.onerror = () => {
      es.close()
    }
    return () => es.close()
  }, [taskId])

  if (!taskId || !task) return null
  const pct = task.total > 0 ? Math.round((task.done / task.total) * 100) : 100

  return (
    <div className="fixed bottom-4 left-4 z-40 w-80 max-w-[calc(100vw-2rem)]">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2 pb-2">
          <CardTitle className="flex items-center gap-2 text-sm">
            {task.status === 'running' ? (
              <Spinner />
            ) : task.status === 'completed' ? (
              <CheckCircle2Icon className="text-success" />
            ) : (
              <XCircleIcon className="text-destructive" />
            )}
            <span className="truncate">{task.title}</span>
          </CardTitle>
          <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="关闭任务卡片">
            <XIcon />
          </Button>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          <Progress value={pct} />
          <div className="flex items-center justify-between text-xs text-muted-foreground tabular-nums">
            <span>
              {task.done} / {task.total}
            </span>
            <div className="flex items-center gap-1.5">
              <Badge variant="secondary">成功 {task.succeeded}</Badge>
              {task.failed > 0 && <Badge variant="destructive">失败 {task.failed}</Badge>}
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
