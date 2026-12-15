import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '@/lib/api-client'
import { qk } from '@/lib/query-keys'
import type { AnalysisCreateInput, AnalysisSettings } from '@/types/api'
import { ANALYSIS_FILE_FORMATS, MAX_ANALYSIS_FILE_BYTES, analysisApi, analysisError } from './api'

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

export function useRevisionText(workspaceId: string, initialText = '', analysisId?: string) {
  const [text, setText] = useState(initialText)
  const [replacement, setReplacement] = useState<{ text: string; name: string }>()
  const [fileError, setFileError] = useState('')
  const [reading, setReading] = useState(false)
  const [importedFilename, setImportedFilename] = useState('')
  const request = useRef<AbortController | null>(null)

  useEffect(() => () => request.current?.abort(), [])

  const changeText = (value: string) => {
    request.current?.abort()
    request.current = null
    setReading(false)
    setFileError('')
    setText(value)
  }

  const importFile = async (file: File) => {
    request.current?.abort()
    request.current = null
    setReading(false)
    setFileError('')
    setReplacement(undefined)
    const extension = file.name.match(/\.([^.]*)$/)?.[1]?.toLowerCase()
    const format = ANALYSIS_FILE_FORMATS.find((format) => format === extension)
    if (!format) {
      setFileError('Выберите файл TXT, Markdown, DOCX или PDF.')
      return
    }
    if (file.size > MAX_ANALYSIS_FILE_BYTES) {
      setFileError('Файл превышает лимит в 200 000 байт.')
      return
    }
    const controller = new AbortController()
    request.current = controller
    setReading(true)
    try {
      const imported = await analysisApi.extractText(workspaceId, file, format, controller.signal, analysisId)
      if (controller.signal.aborted) return
      if (text !== initialText && text.trim()) {
        setReplacement({ text: imported.text, name: file.name })
      } else {
        setText(imported.text)
        setImportedFilename(file.name)
      }
    } catch (error) {
      if (!controller.signal.aborted) setFileError(analysisError(error))
    } finally {
      if (request.current === controller && !controller.signal.aborted) {
        request.current = null
        setReading(false)
      }
    }
  }

  const acceptReplacement = () => {
    if (replacement !== undefined) {
      setText(replacement.text)
      setReplacement(undefined)
      setImportedFilename(replacement.name)
    }
  }

  return {
    text, changeText, reading, importedFilename, fileError, replacement, importFile, acceptReplacement,
    canSave: !reading && replacement === undefined,
    dismissReplacement: () => setReplacement(undefined),
  }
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
