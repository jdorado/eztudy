import { useCallback, useEffect, useRef, useState } from 'react'
import { LearningSpace } from './LearningSpace'
import type { EpubInput } from './EpubExport'
import { Chat } from './Chat'
import type { ContentView } from './content'
import { apiFetch } from './api'
import { useSession } from './session'

type Flag = 'completed_item_ids' | 'held_item_ids'
const toggle = (ids: string[], id: string, on: boolean) => on ? [...ids.filter(value => value !== id), id] : ids.filter(value => value !== id)

export function PublishedSpace() {
  const session = useSession()
  const [content, setContent] = useState<ContentView | null>(null)
  const [error, setError] = useState('')
  const [actionError, setActionError] = useState('')
  // Actions apply on screen at once and save in order behind it; polling waits until the queue is empty.
  const pending = useRef(0)
  const generation = useRef(0)
  const queue = useRef<Promise<void>>(Promise.resolve())
  const marks = useRef(new Map<string, Pick<ContentView, Flag>>())
  const request = useCallback(async (programId?: string) => {
    const response = await apiFetch(session, '/api/content' + (programId ? '/selection' : ''), {
      method: programId ? 'POST' : 'GET',
      headers:{'Content-Type':'application/json'},
      ...(programId ? {body:JSON.stringify({program_id:programId})} : {})
    })
    if (!response.ok) throw new Error('Your learning space could not refresh. Please try again.')
    return {held_item_ids: [], ...await response.json()} as ContentView
  }, [session])
  const show = useCallback((view: ContentView) => {
    if (view.selected_program_id) marks.current.set(view.selected_program_id, {completed_item_ids: view.completed_item_ids, held_item_ids: view.held_item_ids})
    setContent(view)
  }, [])
  const refresh = useCallback(async () => {
    if (pending.current) return
    const started = generation.current
    try {const view = await request(); if (!pending.current && started === generation.current) {show(view); setError('')}}
    catch (failure) {setError((failure as Error).message)}
  }, [request, show])
  useEffect(() => {void refresh(); const timer = setInterval(() => void refresh(), 5000); return () => clearInterval(timer)}, [refresh])
  /** Show the change now, save it in order, then read the canonical view back; a failed save restores it. */
  function act(optimistic: (view: ContentView) => ContentView, save: () => Promise<ContentView | void>, failure: string) {
    setContent(view => view && optimistic(view))
    setActionError('')
    pending.current += 1
    generation.current += 1
    queue.current = queue.current.then(async () => {
      let fresh = false
      try {const view = await save(); if (view && pending.current === 1) {show(view); fresh = true}}
      catch {setActionError(failure)}
      finally {pending.current -= 1}
      if (!pending.current && !fresh) await refresh()
    })
  }
  const itemPath = (programId: string, itemId: string) => `/api/content/programs/${encodeURIComponent(programId)}/items/${encodeURIComponent(itemId)}`
  const post = (path: string, body: object, failure: string) => async () => {
    const response = await apiFetch(session, path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})
    if (!response.ok) throw new Error(failure)
  }
  function select(programId: string) {
    act(view => ({...view, selected_program_id: programId, ...(marks.current.get(programId) ?? {completed_item_ids: [], held_item_ids: []})}),
      () => request(programId), 'That Program could not be opened. Please try again.')
  }
  function setFlag(flag: Flag, programId: string, itemId: string, on: boolean) {
    const failure = flag === 'completed_item_ids' ? 'Completion could not be saved. Please try again.' : 'Hold could not be saved. Please try again.'
    act(view => ({...view, [flag]: toggle(view[flag], itemId, on)}),
      post(itemPath(programId, itemId) + (flag === 'completed_item_ids' ? '/completion' : '/hold'), flag === 'completed_item_ids' ? {completed: on} : {held: on}, failure), failure)
  }
  function deleteItem(programId: string, itemId: string) {
    act(view => ({...view, programs: view.programs.map(program => program.id === programId ? {...program, items: program.items.filter(item => item.id !== itemId)} : program)}),
      async () => {
        const response = await apiFetch(session, itemPath(programId, itemId), {method: 'DELETE'})
        if (!response.ok) throw new Error('delete')
        return {held_item_ids: [], ...await response.json()} as ContentView
      }, 'Item could not be deleted, so it was restored. Please try again.')
  }
  async function exportEpub(input: EpubInput) {
    const path = (input.kind === 'item' || input.kind === 'attachment')
      ? `/api/content/programs/${encodeURIComponent(input.programId)}/items/${encodeURIComponent(input.itemId)}/private-epub${input.kind === 'item' ? '?notes=true' : ''}`
      : '/api/content/private-epub'
    const response = await apiFetch(session, path, {
      method: (input.kind === 'item' || input.kind === 'attachment') ? 'GET' : 'POST',
      headers: {'Content-Type': 'application/json'},
      ...((input.kind === 'item' || input.kind === 'attachment') ? {} : {body: JSON.stringify(input)}),
    })
    if (!response.ok) {
      const failure = await response.json().catch(() => null)
      throw new Error(typeof failure?.detail === 'string' ? failure.detail : 'Could not prepare the EPUB. Please try again.')
    }
    return response.blob()
  }
  if (!content) return <main className="timeline-empty"><p className="status" role="status">{error || 'Opening your learning space…'}</p>{error && <button onClick={() => void refresh()}>Try again</button>}</main>
  return <LearningSpace notice={actionError || error} content={content} identity={session.identity} onSignOut={session.signOut} onSelectProgram={select}
    onSetCompletion={(programId, itemId, on) => setFlag('completed_item_ids', programId, itemId, on)} onSetHold={(programId, itemId, on) => setFlag('held_item_ids', programId, itemId, on)}
    onDeleteItem={deleteItem} onExportEpub={exportEpub}
    coach={itemId => <Chat key={content.selected_program_id ?? 'general'} programId={content.selected_program_id} itemId={itemId} />} />
}
