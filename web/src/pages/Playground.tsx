import { useEffect, useState } from 'react'
import { BrainIcon, SendIcon, Trash2Icon } from 'lucide-react'
import { toast } from 'sonner'
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Combobox } from '@/components/ui/combobox'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Field, FieldLabel } from '@/components/ui/field'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupTextarea,
} from '@/components/ui/input-group'
import { Spinner } from '@/components/ui/spinner'
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from '@/components/ui/message-scroller'
import { Message, MessageContent, MessageFooter, MessageHeader } from '@/components/ui/message'
import { Bubble, BubbleContent } from '@/components/ui/bubble'
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from '@/components/ui/trace'
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { apiFetch } from '@/lib/api'
import type { ModelItem } from '@/types'

interface ChatMsg {
  id: string
  role: 'user' | 'assistant'
  content: string
  reasoning?: string
  meta?: string
}

export function PlaygroundPage() {
  const [models, setModels] = useState<ModelItem[]>([])
  const [model, setModel] = useState('')
  const [protocol, setProtocol] = useState<'openai_chat' | 'openai_responses' | 'anthropic'>('openai_chat')
  const [effort, setEffort] = useState('default')
  const [messages, setMessages] = useState<ChatMsg[]>([])
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)

  useEffect(() => {
    apiFetch<{ models: ModelItem[] }>('/api/models')
      .then((res) => {
        setModels(res.models)
        if (res.models.length > 0 && !model) setModel(res.models[0].id)
      })
      .catch(() => undefined)
  }, [])

  const send = async () => {
    const text = input.trim()
    if (!text || !model || streaming) return
    const userMsg: ChatMsg = { id: crypto.randomUUID(), role: 'user', content: text }
    const assistantId = crypto.randomUUID()
    const history = [...messages, userMsg]
    setMessages([...history, { id: assistantId, role: 'assistant', content: '', reasoning: '' }])
    setInput('')
    setStreaming(true)

    try {
      const resp = await fetch('/api/playground/stream', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          model,
          protocol,
          reasoning_effort: effort === 'default' ? undefined : effort,
          messages: history.map((m) => ({ role: m.role, content: m.content })),
        }),
      })
      if (!resp.ok || !resp.body) {
        const errText = await resp.text()
        throw new Error(errText || `HTTP ${resp.status}`)
      }
      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let metaLabel = ''
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''
        for (const rawLine of lines) {
          const line = rawLine.trim()
          if (!line.startsWith('data:')) continue
          const jsonStr = line.slice(5).trim()
          if (!jsonStr) continue
          const frame = JSON.parse(jsonStr)
          if (frame.error) {
            toast.error(String(frame.error))
            continue
          }
          if (frame.meta) {
            metaLabel = `${frame.meta.plugin_id} · ${frame.meta.protocol}`
          }
          if (frame.content || frame.reasoning) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? {
                      ...m,
                      content: m.content + (frame.content || ''),
                      reasoning: (m.reasoning || '') + (frame.reasoning || ''),
                      meta: metaLabel || m.meta,
                    }
                  : m,
              ),
            )
          }
          if (frame.done) {
            const parts = [metaLabel]
            if (frame.ttft_ms != null) parts.push(`TTFT ${frame.ttft_ms}ms`)
            if (frame.elapsed_ms != null) parts.push(`${frame.elapsed_ms}ms`)
            if (frame.usage?.total_tokens) parts.push(`${frame.usage.total_tokens} tok`)
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, meta: parts.filter(Boolean).join(' · ') } : m,
              ),
            )
          }
        }
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '请求失败')
    } finally {
      setStreaming(false)
    }
  }

  return (
    <div className="flex h-[calc(100vh-7rem)] flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <Field orientation="horizontal" className="w-72 items-center gap-2">
            <FieldLabel className="shrink-0">模型</FieldLabel>
            <Combobox
              value={model}
              onValueChange={setModel}
              placeholder="选择模型"
              searchPlaceholder="搜索模型 ID..."
              options={models.map((m) => ({
                value: m.id,
                label: m.id,
                description: m.plugin_id,
              }))}
            />
          </Field>

          <ToggleGroup
            type="single"
            value={protocol}
            onValueChange={(v) => v && setProtocol(v as typeof protocol)}
            variant="outline"
            size="sm"
          >
            <ToggleGroupItem value="openai_chat">OpenAI Chat</ToggleGroupItem>
            <ToggleGroupItem value="openai_responses">Responses</ToggleGroupItem>
            <ToggleGroupItem value="anthropic">Anthropic</ToggleGroupItem>
          </ToggleGroup>

          <Combobox
            value={effort}
            onValueChange={setEffort}
            searchable={false}
            placeholder="推理强度"
            className="w-32"
            options={[
              { value: 'default', label: '默认推理' },
              { value: 'low', label: 'Low' },
              { value: 'medium', label: 'Medium' },
              { value: 'high', label: 'High' },
            ]}
          />
        </div>

        <Button variant="outline" size="sm" onClick={() => setMessages([])} disabled={streaming || !messages.length}>
          <Trash2Icon data-icon="inline-start" />
          清空对话
        </Button>
      </div>

      <Card className="flex min-h-0 flex-1 flex-col">
        <CardHeader className="flex flex-row items-center justify-between border-b py-3">
          <CardTitle className="text-sm font-medium">流式会话实测</CardTitle>
          <Badge variant="secondary">{protocol}</Badge>
        </CardHeader>
        <CardContent className="flex min-h-0 flex-1 flex-col gap-3 p-0">
          <MessageScrollerProvider autoScroll>
            <MessageScroller className="min-h-0 flex-1">
              <MessageScrollerViewport>
                <MessageScrollerContent className="flex flex-col gap-4 p-4">
                  {messages.length === 0 && (
                    <Empty>
                      <EmptyHeader>
                        <EmptyTitle>开始一次多协议实测</EmptyTitle>
                        <EmptyDescription>
                          选择模型与协议（OpenAI Chat / Responses / Anthropic），实时观测首字延迟、思考过程与 Token 消耗。
                        </EmptyDescription>
                      </EmptyHeader>
                    </Empty>
                  )}
                  {messages.map((m) => (
                    <MessageScrollerItem
                      key={m.id}
                      messageId={m.id}
                      scrollAnchor={m.role === 'user'}
                    >
                      <Message align={m.role === 'user' ? 'end' : 'start'}>
                        <MessageContent>
                          <MessageHeader>{m.role === 'user' ? '你' : model}</MessageHeader>
                          {m.reasoning && (
                            <Trace>
                              <TraceCollapsible defaultOpen={streaming && m.id === messages[messages.length - 1]?.id}>
                                <TraceCollapsibleTrigger>
                                  <TraceLine status={streaming && !m.content ? 'running' : undefined}>
                                    <TraceIcon>
                                      <BrainIcon />
                                    </TraceIcon>
                                    <TraceTitle>{streaming && !m.content ? '思考中' : '思考过程'}</TraceTitle>
                                  </TraceLine>
                                </TraceCollapsibleTrigger>
                                <TraceCollapsibleContent>{m.reasoning}</TraceCollapsibleContent>
                              </TraceCollapsible>
                            </Trace>
                          )}
                          <Bubble variant={m.role === 'user' ? 'default' : 'muted'} align={m.role === 'user' ? 'end' : 'start'}>
                            <BubbleContent className="whitespace-pre-wrap">
                              {m.content || (streaming ? <span className="shimmer">生成中...</span> : '—')}
                            </BubbleContent>
                          </Bubble>
                          {m.meta && <MessageFooter className="tabular-nums">{m.meta}</MessageFooter>}
                        </MessageContent>
                      </Message>
                    </MessageScrollerItem>
                  ))}
                </MessageScrollerContent>
              </MessageScrollerViewport>
              <MessageScrollerButton />
            </MessageScroller>
          </MessageScrollerProvider>

          <div className="border-t p-3">
            <InputGroup>
              <InputGroupTextarea
                placeholder="输入测试消息，Enter 发送，Shift+Enter 换行..."
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    void send()
                  }
                }}
              />
              <InputGroupAddon align="inline-end">
                <Button size="sm" disabled={streaming || !input.trim() || !model} onClick={() => void send()}>
                  {streaming ? <Spinner data-icon="inline-start" /> : <SendIcon data-icon="inline-start" />}
                  发送
                </Button>
              </InputGroupAddon>
            </InputGroup>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
