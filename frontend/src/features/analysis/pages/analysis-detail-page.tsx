import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { ConfirmDialog } from '@/components/confirm-dialog'
import { useWorkspace } from '@/features/workspaces/workspace-context'
import type { AnalysisFragment } from '@/types/api'
import { useAnalysis, useAnalysisActions, useRevisionText } from '../hooks'
import { analysisError, validText } from '../api'
import { AnalysisForm, RevisionText } from '../components/analysis-form'

function RevisionForm({ workspaceId, analysisId, initialText, pending, onCancel, onSubmit }: {
  workspaceId: string
  analysisId: string
  initialText: string
  pending: boolean
  onCancel: () => void
  onSubmit: (text: string) => Promise<void>
}) {
  const draft = useRevisionText(workspaceId, initialText, analysisId)
  const [error, setError] = useState('')

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (pending || !draft.canSave) return
    setError('')
    if (!validText(draft.text)) {
      setError('Введите текст до 200 000 символов без нулевого символа.')
      return
    }
    try {
      await onSubmit(draft.text)
    } catch (error) {
      setError(analysisError(error))
    }
  }

  return (
    <form className="grid min-w-0 grid-cols-1 gap-4" onSubmit={(event) => void submit(event)}>
      <RevisionText draft={draft} disabled={pending} />
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="ghost" type="button" disabled={pending} onClick={onCancel}>Отмена</Button>
        <Button type="submit" disabled={pending || !draft.canSave}>
          {pending ? 'Сохранение…' : 'Добавить редакцию'}
        </Button>
      </div>
    </form>
  )
}

function Fragments({ fragments }: { fragments: AnalysisFragment[] }) {
  return (
    <div className="grid gap-3">
      {fragments.map((fragment) => (
          <div key={fragment.number} className="min-w-0">
            {fragment.kind === 'heading' ? (
              <div className="mb-2 mt-4" style={{ paddingLeft: `${Math.min(fragment.section_path.length - 1, 5) * 12}px` }}>
                <h3 className="break-words font-semibold">{fragment.section_path.at(-1) ?? fragment.text}</h3>
                <p className="mt-1 text-xs text-muted-foreground">Фрагмент {fragment.number} · Заголовок раздела</p>
              </div>
            ) : (
              <div className="rounded-xl border bg-card p-4">
                <p className="mb-2 text-xs text-muted-foreground">
                  Фрагмент {fragment.number}{fragment.source_number ? ` · Пункт ${fragment.source_number}` : ''}
                </p>
                {fragment.introduction && (
                  <p className="mb-2 whitespace-pre-wrap break-words text-sm text-muted-foreground">
                    {fragment.introduction}
                  </p>
                )}
                <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">{fragment.text}</p>
              </div>
            )}
          </div>
      ))}
    </div>
  )
}

export default function AnalysisDetailPage() {
  const { analysisId = '' } = useParams()
  const { id } = useWorkspace()
  const [revision, setRevision] = useState<number>()
  const analysis = useAnalysis(id, analysisId, revision)
  const { update, addRevision, remove } = useAnalysisActions(id, analysisId)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [revisionOpen, setRevisionOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const navigate = useNavigate()
  const a = analysis.data
  const latest = !!a && a.revision.number === a.latest_revision

  const deleteAnalysis = async () => {
    try {
      await remove.mutateAsync()
      navigate(`/w/${id}/analysis`)
    } catch (error) {
      toast.error(analysisError(error))
    }
  }

  return (
    <div className="mx-auto grid min-w-0 max-w-5xl grid-cols-1 gap-5">
      <Link className="w-fit text-sm text-muted-foreground hover:text-foreground" to={`/w/${id}/analysis`}>
        ← Все анализы
      </Link>
      {analysis.isLoading && <Skeleton className="h-64 rounded-2xl" />}
      {analysis.isError && (
        <div role="alert" className="grid justify-items-start gap-3">
          <p className="text-destructive">{analysisError(analysis.error)}</p>
          <Button variant="outline" onClick={() => void analysis.refetch()}>Повторить</Button>
        </div>
      )}
      {a && !analysis.isError && <>
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight [overflow-wrap:anywhere]">{a.title}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {a.visibility === 'workspace'
              ? 'Доступен всему пространству' : 'Доступен автору, администраторам и приглашённым'}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {a.can_add_revision && latest && (
            <Button onClick={() => setRevisionOpen(true)}>Новая редакция</Button>
          )}
          {a.can_manage && latest && <>
            <Button variant="outline" onClick={() => setSettingsOpen(true)}>Название и доступ</Button>
            <Button variant="destructive" disabled={remove.isPending} onClick={() => setDeleteOpen(true)}>
              Удалить
            </Button>
          </>}
        </div>
        <div className="grid gap-2">
          <label htmlFor="analysis-revision" className="text-sm font-medium">Редакция</label>
          <select id="analysis-revision" className="h-10 w-full min-w-0 rounded-md border bg-background px-3 text-sm"
            value={a.revision.number} onChange={(e) => {
              setRevision(Number(e.target.value) === a.latest_revision ? undefined : Number(e.target.value))
              setSettingsOpen(false)
              setRevisionOpen(false)
            }}>
            {a.revisions.map((r) => (
              <option key={r.number} value={r.number}>
                {r.number} · {r.created_by.full_name} · {new Date(r.created_at).toLocaleString('ru-RU')}
              </option>
            ))}
          </select>
          <p className="text-sm text-muted-foreground">
            {latest ? 'Последняя редакция. Сохранённый текст неизменяем.' : 'Старая редакция · Только чтение'}
          </p>
        </div>
        <details className="min-w-0 rounded-xl border bg-card p-4">
          <summary className="cursor-pointer text-sm font-medium">Полный исходный текст</summary>
          <pre className="mt-4 whitespace-pre-wrap break-words font-sans text-sm leading-relaxed">{a.revision.text}</pre>
        </details>
        <section className="min-w-0">
          <h2 className="mb-3 text-lg font-semibold">Фрагменты ({a.revision.fragments.length})</h2>
          {a.revision.fragments.length ? <Fragments fragments={a.revision.fragments} /> : (
            <p className="text-muted-foreground">Фрагменты не найдены. Исходный текст доступен выше.</p>
          )}
        </section>
        <Dialog open={settingsOpen && a.can_manage && latest}
          onOpenChange={(open) => { if (!update.isPending) setSettingsOpen(open) }}>
          <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
            <DialogHeader>
              <DialogTitle>Название и доступ</DialogTitle>
              <DialogDescription>Изменения применяются к анализу целиком.</DialogDescription>
            </DialogHeader>
            {settingsOpen && <AnalysisForm workspaceId={id} authorId={a.created_by.id} initial={a}
              pending={update.isPending} onCancel={() => setSettingsOpen(false)}
              onSubmit={async ({ title, visibility, invited_members }) => {
                await update.mutateAsync({ title, visibility, invited_members })
                setSettingsOpen(false)
                toast.success('Настройки сохранены')
              }} />}
          </DialogContent>
        </Dialog>
        <Dialog open={revisionOpen && a.can_add_revision && latest}
          onOpenChange={(open) => { if (!addRevision.isPending) setRevisionOpen(open) }}>
          <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
            <DialogHeader>
              <DialogTitle>Новая редакция</DialogTitle>
              <DialogDescription>
                Текст последней редакции уже подставлен. После сохранения редакцию нельзя изменить.
              </DialogDescription>
            </DialogHeader>
            {revisionOpen && a.can_add_revision && latest && (
              <RevisionForm key={a.id} workspaceId={id} analysisId={a.id} initialText={a.revision.text}
                pending={addRevision.isPending} onCancel={() => setRevisionOpen(false)}
                onSubmit={async (text) => {
                  await addRevision.mutateAsync(text)
                  setRevisionOpen(false)
                  setRevision(undefined)
                  toast.success('Редакция добавлена')
                }} />
            )}
          </DialogContent>
        </Dialog>
        <ConfirmDialog open={deleteOpen && a.can_manage && latest} onOpenChange={setDeleteOpen}
          title="Удалить анализ?" description="Будут удалены все редакции и фрагменты. Отменить удаление нельзя."
          onConfirm={() => void deleteAnalysis()} />
      </>}
    </div>
  )
}
