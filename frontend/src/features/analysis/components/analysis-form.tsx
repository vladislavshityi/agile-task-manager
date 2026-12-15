import { useState, type FormEvent } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Label } from '@/components/ui/label'
import { useMembers } from '@/features/members/hooks'
import { useMe } from '@/features/auth/hooks'
import type { AnalysisCreateInput, AnalysisSettings, AnalysisVisibility, AnalysisAccess } from '@/types/api'
import { analysisError, textLength, validText } from '../api'

export function RevisionText({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const length = textLength(value)
  return (
    <div className="grid min-w-0 grid-cols-1 gap-2">
      <Label htmlFor="analysis-text">Текст ТЗ</Label>
      <Textarea id="analysis-text" value={value} onChange={(e) => onChange(e.target.value)}
        rows={14} required className="max-h-[45vh] resize-y" />
      <p className={length > 200_000 ? 'text-sm text-destructive' : 'text-sm text-muted-foreground'}>
        {length.toLocaleString('ru-RU')} / 200 000 символов
      </p>
    </div>
  )
}

interface Props {
  workspaceId: string
  initial?: AnalysisSettings
  withText?: boolean
  pending: boolean
  onSubmit: (values: AnalysisCreateInput) => Promise<void>
  onCancel: () => void
  authorId?: string
}

export function AnalysisForm({ workspaceId, initial, withText = false, pending, onSubmit, onCancel, authorId }: Props) {
  const [settings, setSettings] = useState<AnalysisSettings>(initial ?? {
    title: '', visibility: 'invited', invited_members: [],
  })
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  const members = useMembers(workspaceId)
  const me = useMe()
  const excludedId = authorId ?? me.data?.id

  const setInvitation = (userId: string, access?: AnalysisAccess) => {
    const others = settings.invited_members.filter((i) => i.user_id !== userId)
    setSettings({ ...settings, invited_members: access ? [...others, { user_id: userId, access }] : others })
  }
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    if (!settings.title.trim() || textLength(settings.title.trim()) > 200 || settings.title.includes('\0')) {
      setError('Введите название от 1 до 200 символов.')
      return
    }
    if (withText && !validText(text)) {
      setError('Введите текст до 200 000 символов без нулевого символа.')
      return
    }
    try {
      await onSubmit({ ...settings, title: settings.title.trim(), text })
    } catch (err) {
      setError(analysisError(err))
    }
  }

  return (
    <form onSubmit={submit} className="grid min-w-0 grid-cols-1 gap-4">
      <div className="grid min-w-0 grid-cols-1 gap-2">
        <Label htmlFor="analysis-title">Название</Label>
        <Input id="analysis-title" value={settings.title}
          onChange={(e) => setSettings({ ...settings, title: e.target.value })} required autoFocus />
      </div>
      {withText && <RevisionText value={text} onChange={setText} />}
      <div className="grid min-w-0 grid-cols-1 gap-2">
        <Label htmlFor="analysis-visibility">Видимость</Label>
        <select id="analysis-visibility" className="h-9 w-full min-w-0 max-w-full rounded-md border bg-background px-3 text-sm"
          value={settings.visibility}
          onChange={(e) => setSettings({ ...settings, visibility: e.target.value as AnalysisVisibility })}>
          <option value="invited">Автор, администраторы и приглашённые</option>
          <option value="workspace">Всё пространство</option>
        </select>
        <p className="text-xs text-muted-foreground">
          Приглашённые с правом редактирования могут добавлять редакции. Наблюдатели всегда имеют только чтение.
        </p>
      </div>
      <fieldset className="grid min-w-0 grid-cols-1 gap-2">
        <legend className="mb-2 text-sm font-medium">Приглашённые участники</legend>
        {members.isLoading && <p className="text-sm text-muted-foreground">Загрузка участников…</p>}
        {members.isError && (
          <p role="alert" className="text-sm text-destructive">
            Не удалось загрузить участников.{' '}
            <button type="button" className="underline" onClick={() => void members.refetch()}>Повторить</button>
          </p>
        )}
        {members.data?.filter((m) => m.user.id !== excludedId && m.role !== 'owner' && m.role !== 'admin').map((m) => {
          const invitation = settings.invited_members.find((i) => i.user_id === m.user.id)
          return (
            <div key={m.user.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <label className="flex min-w-0 items-center gap-2">
                <input type="checkbox" checked={!!invitation}
                  onChange={(e) => setInvitation(m.user.id, e.target.checked ? 'read' : undefined)} />
                <span className="break-all">{m.user.full_name} ({m.user.email})</span>
              </label>
              {invitation && (
                <select aria-label={`Доступ: ${m.user.full_name}`} className="rounded-md border bg-background p-1"
                  value={m.role === 'viewer' ? 'read' : invitation.access} disabled={m.role === 'viewer'}
                  onChange={(e) => setInvitation(m.user.id, e.target.value as AnalysisAccess)}>
                  <option value="read">Чтение</option>
                  <option value="edit">Редактирование</option>
                </select>
              )}
            </div>
          )
        })}
      </fieldset>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" type="button" onClick={onCancel} disabled={pending}>Отмена</Button>
        <Button disabled={pending || members.isLoading || members.isError} type="submit">
          {pending ? 'Сохранение…' : withText ? 'Создать анализ' : 'Сохранить'}
        </Button>
      </div>
    </form>
  )
}
