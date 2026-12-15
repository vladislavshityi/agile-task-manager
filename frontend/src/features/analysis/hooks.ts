import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '@/lib/api-client'
import { qk } from '@/lib/query-keys'
import type { AnalysisCreateInput, AnalysisSettings } from '@/types/api'
import { analysisApi } from './api'

const refreshOnVisit = {
  staleTime: 0,
  gcTime: 0,
  refetchOnWindowFocus: true,
} as const

export function useAnalyses(wid: string) {
  return useQuery({
    queryKey: qk.analyses(wid),
    queryFn: () => analysisApi.list(wid),
    ...refreshOnVisit,
  })
}

export function useAnalysis(wid: string, id: string, revision?: number, enabled = true) {
  return useQuery({
    queryKey: qk.analysisRevision(wid, id, revision),
    queryFn: () => analysisApi.get(wid, id, revision),
    enabled,
    ...refreshOnVisit,
  })
}

export function useCreateAnalysis(wid: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: AnalysisCreateInput) => analysisApi.create(wid, body),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: qk.analyses(wid), exact: true }) },
  })
}

export function useAnalysisActions(wid: string, id: string) {
  const qc = useQueryClient()
  const refresh = () => { void qc.invalidateQueries({ queryKey: qk.analyses(wid) }) }
  const refreshAccess = (error: Error) => {
    if (error instanceof ApiError && (error.status === 403 || error.status === 404)) refresh()
  }

  const update = useMutation({
    mutationFn: (settings: Partial<AnalysisSettings>) => analysisApi.update(id, settings),
    onSuccess: refresh,
    onError: refreshAccess,
  })
  const addRevision = useMutation({
    mutationFn: (text: string) => analysisApi.addRevision(id, text),
    onSuccess: refresh,
    onError: refreshAccess,
  })
  const remove = useMutation({
    mutationFn: () => analysisApi.remove(id),
    onSuccess: () => {
      qc.removeQueries({ queryKey: qk.analysis(wid, id) })
      void qc.invalidateQueries({ queryKey: qk.analyses(wid), exact: true })
    },
    onError: refreshAccess,
  })
  return { update, addRevision, remove }
}
