import { useCallback, useEffect, useRef, useState } from 'react'
import { LearningSpace } from './LearningSpace'
import type { EpubInput } from './EpubExport'
import { Chat } from './Chat'
import type { ContentView } from './content'
import { apiFetch } from './api'
import { useSession } from './session'

export function PublishedSpace() {
  const session = useSession()
  const [content, setContent] = useState<ContentView | null>(null)
  const [error, setError] = useState('')
  const [selecting, setSelecting] = useState(false)
  const busy = useRef(false)
  const reading = useRef<Promise<ContentView> | null>(null)
  const request = useCallback(async (programId?: string) => {
    const response = await apiFetch(session, '/api/content' + (programId ? '/selection' : ''), {
      method: programId ? 'POST' : 'GET',
      headers:{'Content-Type':'application/json'},
      ...(programId ? {body:JSON.stringify({program_id:programId})} : {})
    })
    if (!response.ok) throw new Error('Your learning space could not refresh. Please try again.')
    return response.json() as Promise<ContentView>
  }, [session])
  const refresh = useCallback(async () => {
    if (busy.current) { await reading.current?.catch(() => {}); return }
    busy.current = true
    try {reading.current = request(); setContent(await reading.current); setError('')}
    catch (failure) {setError((failure as Error).message)}
    finally {busy.current = false; reading.current = null}
  }, [request])
  useEffect(() => {void refresh(); const timer = setInterval(() => void refresh(), 5000); return () => clearInterval(timer)}, [refresh])
  async function select(programId: string) {
    // Await an in-flight read before selecting; prevent an older result overwriting selection.
    setSelecting(true)
    await reading.current?.catch(() => {})
    busy.current = true
    try {setContent(await request(programId)); setError('')}
    catch (failure) {setError((failure as Error).message)}
    finally {busy.current = false; setSelecting(false)}
  }
  async function setCompletion(programId: string, itemId: string, completed: boolean) {
    await reading.current?.catch(() => {})
    busy.current = true
    try {
      const response = await apiFetch(session, `/api/content/programs/${encodeURIComponent(programId)}/items/${encodeURIComponent(itemId)}/completion`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({completed}),
      })
      if (!response.ok) throw new Error('Completion could not be saved. Please try again.')
      setContent(await request())
      setError('')
    } finally { busy.current = false }
  }
  async function deleteItem(programId: string, itemId: string) {
    await reading.current?.catch(() => {})
    busy.current = true
    try {
      const response = await apiFetch(session, `/api/content/programs/${encodeURIComponent(programId)}/items/${encodeURIComponent(itemId)}`, {method: 'DELETE'})
      if (!response.ok) throw new Error('Item could not be deleted. Please try again.')
      setContent(await request())
      setError('')
    } finally { busy.current = false }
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
  if (!content || selecting) return <main className="timeline-empty"><p className="status" role="status">{error || (selecting ? 'Opening Program…' : 'Opening your learning space…')}</p>{error && <button onClick={() => void refresh()}>Try again</button>}</main>
  return <LearningSpace notice={error} content={content} identity={session.identity} onSignOut={session.signOut} onSelectProgram={id => void select(id)} onSetCompletion={setCompletion} onDeleteItem={deleteItem} onExportEpub={exportEpub}
    coach={itemId => <Chat key={content.selected_program_id ?? 'general'} programId={content.selected_program_id} itemId={itemId} />} />
}
