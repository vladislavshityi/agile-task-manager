import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { FileText, Plus } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { EmptyState } from '@/components/empty-state'
import { PageHeader } from '@/components/page-header'
import { useWorkspace } from '@/features/workspaces/workspace-context'
import { useAnalyses, useCreateAnalysis } from '../hooks'
import { analysisError } from '../api'
import { AnalysisForm } from '../components/analysis-form'

export default function AnalysisListPage() {
  const { id, can } = useWorkspace()
  const analyses = useAnalyses(id)
  const create = useCreateAnalysis(id)
  const navigate = useNavigate()
  const [creating, setCreating] = useState(false)

  return (
    <div className="mx-auto grid min-w-0 max-w-5xl grid-cols-1 gap-6">
      <PageHeader title="Анализ ТЗ" description="Технические задания, редакции и фрагменты"
        actions={can('member') && (
          <Button onClick={() => setCreating(true)}><Plus className="size-4" />Новый анализ</Button>
        )} />
      {analyses.isLoading && <Skeleton className="h-40 rounded-2xl" />}
      {analyses.isError && (
        <div role="alert" className="grid justify-items-start gap-3">
          <p className="text-destructive">{analysisError(analyses.error)}</p>
          <Button variant="outline" onClick={() => void analyses.refetch()}>Повторить</Button>
        </div>
      )}
      {analyses.data?.length === 0 && <EmptyState icon={FileText} title="Доступных анализов пока нет" />}
      <div className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2">
        {analyses.data?.map((a) => (
          <Link key={a.id} to={`/w/${id}/analysis/${a.id}`}
            className="min-w-0 rounded-2xl border bg-card p-5 transition-colors hover:bg-muted/50">
            <h2 className="font-semibold [overflow-wrap:anywhere]">{a.title}</h2>
            <p className="mt-2 text-sm text-muted-foreground">
              Редакция {a.latest_revision} · {a.visibility === 'workspace' ? 'Всё пространство' : 'По приглашению'}
            </p>
            <p className="mt-1 break-words text-xs text-muted-foreground">
              {a.created_by.full_name} · {new Date(a.created_at).toLocaleString('ru-RU')}
            </p>
          </Link>
        ))}
      </div>
      <Dialog open={creating} onOpenChange={(open) => { if (!create.isPending) setCreating(open) }}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>Новый анализ</DialogTitle>
            <DialogDescription>
              Введите текст ТЗ или загрузите файл. После сохранения редакцию нельзя изменить.
            </DialogDescription>
          </DialogHeader>
          {creating && <AnalysisForm key={id} workspaceId={id} withText pending={create.isPending}
            onCancel={() => setCreating(false)} onSubmit={async (values) => {
              const result = await create.mutateAsync(values)
              setCreating(false)
              navigate(`/w/${id}/analysis/${result.id}`)
            }} />}
        </DialogContent>
      </Dialog>
    </div>
  )
}
