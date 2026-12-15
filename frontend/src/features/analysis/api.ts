import { api, ApiError, errorMessage } from '@/lib/api-client'
import type { Analysis, AnalysisCreateInput, AnalysisSettings, AnalysisSummary } from '@/types/api'

export const analysisApi = {
  list: (wid: string) => api.get<AnalysisSummary[]>(`/workspaces/${wid}/analyses`),
  get: (wid: string, id: string, revision?: number) =>
    api.get<Analysis>(`/analyses/${id}`, { workspace_id: wid, revision }),
  create: (wid: string, body: AnalysisCreateInput) =>
    api.post<Analysis>(`/workspaces/${wid}/analyses`, body),
  update: (id: string, body: Partial<AnalysisSettings>) => api.patch<Analysis>(`/analyses/${id}`, body),
  addRevision: (id: string, text: string) => api.post<Analysis>(`/analyses/${id}/revisions`, { text }),
  remove: (id: string) => api.delete(`/analyses/${id}`),
}

const errors: Record<string, string> = {
  analysis_not_found: 'Анализ не найден или у вас нет доступа.',
  analysis_revision_not_found: 'Эта редакция не найдена.',
  analysis_manage_forbidden: 'У вас нет права управлять этим анализом.',
  analysis_revision_forbidden: 'У вас нет права добавлять редакции.',
  analysis_invite_not_member: 'Один из приглашённых уже не состоит в пространстве. Обновите список участников.',
  analysis_invite_duplicate: 'Участник указан несколько раз.',
  analysis_fragment_limit: 'В тексте больше 2 000 фрагментов. Сократите текст.',
}

export function analysisError(error: unknown) {
  if (!(error instanceof ApiError)) return errorMessage(error)
  if (errors[error.code]) return errors[error.code]
  if (error.status === 422) return 'Проверьте название, текст (до 200 000 символов) и список участников.'
  if (error.status === 403) return 'Недостаточно прав для этого действия.'
  if (error.status === 404) return 'Анализ или пространство не найдены.'
  if (error.status === 401) return 'Сессия истекла. Войдите снова.'
  if (error.status >= 500) return 'Ошибка сервера. Попробуйте ещё раз позже.'
  return error.status === 0 ? error.message : 'Не удалось выполнить запрос. Попробуйте ещё раз.'
}

export const textLength = (text: string) => Array.from(text).length
export const validText = (text: string) => text.trim().length > 0 && textLength(text) <= 200_000 && !text.includes('\0')
