import { useEffect, useState } from 'react'
import { GiftIcon, WalletIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Field, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Empty, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { useAuth } from '@/context/auth'
import { apiFetch } from '@/lib/api'
import { formatDateTime, formatUsd } from '@/lib/format'

interface LedgerItem {
  id: string
  kind: string
  delta_micro: number
  balance_after_micro: number
  remark: string
  created_at: string | null
}

export function BillingPage() {
  const { user, refresh } = useAuth()
  const [code, setCode] = useState('')
  const [items, setItems] = useState<LedgerItem[]>([])
  const [busy, setBusy] = useState(false)

  const load = async () => {
    const res = await apiFetch<{ items: LedgerItem[] }>('/api/billing/ledger')
    setItems(res.items)
  }

  useEffect(() => {
    void load()
  }, [])

  const redeem = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!code.trim()) return
    setBusy(true)
    try {
      const res = await apiFetch<{ added_micro: number }>('/api/billing/redeem', {
        method: 'POST',
        body: JSON.stringify({ code: code.trim() }),
      })
      toast.success(`兑换成功，已到账 ${formatUsd(res.added_micro)}`)
      setCode('')
      await Promise.all([load(), refresh()])
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '兑换失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">钱包充值</h1>
        <p className="text-sm text-muted-foreground">查看可用余额、核销兑换码与历史账单流水</p>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between pb-2">
            <div>
              <CardTitle className="text-sm font-medium text-muted-foreground">当前可用余额</CardTitle>
              <CardDescription>微单位精确计费 (USD)</CardDescription>
            </div>
            <WalletIcon className="text-muted-foreground" />
          </CardHeader>
          <CardContent className="flex flex-col gap-1">
            <span className="text-3xl font-semibold tabular-nums">{formatUsd(user?.quota_micro)}</span>
            <span className="text-xs text-muted-foreground tabular-nums">
              累计已消耗 {formatUsd(user?.used_quota_micro)}
            </span>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">兑换码核销</CardTitle>
            <CardDescription>输入管理员发放的 `KR-...` 兑换码为账户充值</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={redeem} className="flex flex-col gap-3">
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="redeem-code" className="sr-only">兑换码</FieldLabel>
                  <div className="flex gap-2">
                    <Input
                      id="redeem-code"
                      value={code}
                      onChange={(e) => setCode(e.target.value)}
                      placeholder="KR-XXXX-XXXX"
                      className="font-mono"
                    />
                    <Button type="submit" disabled={busy || !code.trim()}>
                      <GiftIcon data-icon="inline-start" />
                      兑换
                    </Button>
                  </div>
                </Field>
              </FieldGroup>
            </form>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">收支流水</CardTitle>
        </CardHeader>
        <CardContent>
          {items.length === 0 ? (
            <Empty>
              <EmptyHeader>
                <EmptyTitle>暂无账单记录</EmptyTitle>
              </EmptyHeader>
            </Empty>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>时间</TableHead>
                  <TableHead>类型</TableHead>
                  <TableHead className="text-right">变动额度</TableHead>
                  <TableHead className="text-right">变动后余额</TableHead>
                  <TableHead>备注</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((it) => (
                  <TableRow key={it.id}>
                    <TableCell className="text-xs text-muted-foreground tabular-nums">
                      {formatDateTime(it.created_at)}
                    </TableCell>
                    <TableCell>
                      <Badge variant="secondary">{it.kind}</Badge>
                    </TableCell>
                    <TableCell className="text-right font-mono text-xs tabular-nums">
                      {it.delta_micro >= 0 ? '+' : ''}
                      {formatUsd(it.delta_micro)}
                    </TableCell>
                    <TableCell className="text-right font-mono text-xs tabular-nums">
                      {formatUsd(it.balance_after_micro)}
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground">{it.remark}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
