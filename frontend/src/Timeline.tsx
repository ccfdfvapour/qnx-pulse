import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'
import { ArrowLeft, ArrowRight, ChevronLeft, ChevronRight, Focus, Maximize2, Search, ZoomIn, ZoomOut } from 'lucide-react'
import type { Finding, Report, Span, Transaction } from './types'
import { time } from './api'

export const palette: Record<string, string> = { RUNNING: '#4fdcbc', READY: '#5b86c9', SEND: '#f0b968', REPLY: '#e2915a', MUTEX: '#f07c78', RECEIVE: '#3f4d63', NANOSLEEP: '#273447', BLOCKED: '#9079d4', UNKNOWN: '#3a4558' }
const darkText = new Set(['RUNNING', 'SEND', 'REPLY', 'MUTEX'])
const stateOrder = ['RUNNING', 'READY', 'SEND', 'REPLY', 'MUTEX', 'BLOCKED', 'RECEIVE', 'NANOSLEEP', 'UNKNOWN']
const ROW = 54, BAR_Y = 19, BAR_H = 19, MINI_H = 30, AXIS_H = 42
const ROLE_LABEL: Record<string, string> = { victim: 'Victim', waiting: 'Waits on', holder: 'Holder', interferer: 'Interferer', late: 'Late job', client: 'Client', server: 'Server' }

function niceStep(raw: number) {
  const p = 10 ** Math.floor(Math.log10(Math.max(raw, 1e-6)))
  const n = raw / p
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p
}
function tickLabel(ts: number, step: number) {
  const decimals = Math.max(0, Math.min(3, -Math.floor(Math.log10(step / 1000))))
  return `${(ts / 1000).toFixed(decimals)}`
}
const num = (v: unknown) => (typeof v === 'number' ? v : null)
const str = (v: unknown) => (typeof v === 'string' ? v : null)

export function findingRoles(f: Finding | null): Record<string, string> {
  const roles: Record<string, string> = {}
  if (!f) return roles
  const ev = f.evidence
  if (f.kind === 'priority_inversion' && Array.isArray(ev.chain)) {
    const chain = ev.chain.filter((c): c is string => typeof c === 'string')
    chain.forEach((id, i) => { roles[id] = i === 0 ? 'victim' : i === chain.length - 1 ? 'holder' : 'waiting' })
    const interferer = str(ev.interferer)
    if (interferer) roles[interferer] = 'interferer'
  } else if (f.kind === 'deadline_miss') {
    const t = str(ev.thread) ?? f.threads[0]
    if (t) roles[t] = 'late'
  } else if (f.kind === 'ipc_bottleneck' && ev.worst && typeof ev.worst === 'object') {
    const w = ev.worst as Record<string, unknown>
    const s = str(w.sender), r = str(w.receiver)
    if (s) roles[s] = 'client'
    if (r) roles[r] = 'server'
  }
  return roles
}

type Hover = { span: Span; px: number; row: number }
export default function Timeline({ report, selected, onSelect, focusKey = 0 }: { report: Report; selected: Finding | null; onSelect: (f: Finding) => void; focusKey?: number }) {
  const origin = report.start_us
  const duration = Math.max(report.duration_us, 1)
  const minWin = Math.min(duration, 20)
  const clamp = (s: number, w: number): [number, number] => {
    const width = Math.min(duration, Math.max(minWin, w))
    const begin = Math.min(origin + duration - width, Math.max(origin, s))
    return [begin, begin + width]
  }
  const [view, setView] = useState<[number, number]>([origin, origin + duration])
  const [filter, setFilter] = useState('')
  const [arrows, setArrows] = useState(true)
  const [hover, setHover] = useState<Hover | null>(null)
  const [cursor, setCursor] = useState<number | null>(null)
  const [sel, setSel] = useState<[number, number] | null>(null)
  const [dragging, setDragging] = useState(false)
  const [width, setWidth] = useState(900)
  const bodyRef = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; left: number; start: number; mode: 'pan' | 'select'; moved: boolean } | null>(null)
  const suppressClick = useRef(false)

  const [start, end] = view
  const win = end - start
  const zoom = duration / win
  const x = (ts: number) => (ts - start) / win * width
  const names = useMemo(() => new Map(report.threads.map(t => [t.id, t.name])), [report])
  const threads = report.threads.filter(t => `${t.name} ${t.id}`.toLowerCase().includes(filter.toLowerCase()))
  const rowOf = (id: string | null | undefined) => (id ? threads.findIndex(t => t.id === id) : -1)
  const height = Math.max(threads.length * ROW, 80)
  const inversions = useMemo(() => report.findings.filter(f => f.kind === 'priority_inversion' && f.start_us != null && f.end_us != null), [report])
  const invIndex = selected ? inversions.findIndex(f => f.id === selected.id) : -1
  const roles = findingRoles(selected)
  const missedJobs = useMemo(() => new Set(report.findings.filter(f => f.kind === 'deadline_miss').map(f => str(f.evidence.job_id))), [report])
  const visible = useMemo(() => report.spans.filter(s => s.end_us > start && s.start_us < end), [report, start, end])
  const states = useMemo(() => stateOrder.filter(s => report.spans.some(sp => sp.state === s)), [report])
  const worst = selected?.kind === 'ipc_bottleneck' && selected.evidence.worst && typeof selected.evidence.worst === 'object' ? selected.evidence.worst as Record<string, unknown> : null
  const isWorst = (t: Transaction) => !!worst && worst.start_us === t.start_us && worst.sender === t.sender

  useLayoutEffect(() => {
    const el = bodyRef.current
    if (!el) return
    setWidth(Math.max(200, el.clientWidth))
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(200, entry.contentRect.width)))
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  function zoomAt(factor: number, anchor = start + win / 2) {
    const next = Math.min(duration, Math.max(minWin, win * factor))
    setView(clamp(anchor - (anchor - start) * (next / win), next))
  }
  function panBy(fraction: number) { setView(clamp(start + fraction * win, win)) }
  function reset() { setView([origin, origin + duration]) }
  function focus(f: Finding | null) {
    if (f?.start_us == null || f.end_us == null) { reset(); return }
    const size = Math.max((f.end_us - f.start_us) * 1.6, minWin * 4)
    setView(clamp((f.start_us + f.end_us) / 2 - size / 2, size))
  }
  function step(dir: number) {
    if (!inversions.length) return
    const next = inversions[(invIndex < 0 ? (dir > 0 ? 0 : inversions.length - 1) : (invIndex + dir + inversions.length) % inversions.length)]
    onSelect(next); focus(next)
  }

  const api = useRef({ zoomAt, panBy })
  api.current = { zoomAt, panBy }
  const geometry = useRef({ start, win, width })
  geometry.current = { start, win, width }
  useEffect(() => {
    const el = bodyRef.current
    if (!el) return
    const wheel = (event: WheelEvent) => {
      const g = geometry.current
      if (event.ctrlKey || event.metaKey) {
        event.preventDefault()
        const bounds = el.getBoundingClientRect()
        api.current.zoomAt(Math.exp(event.deltaY * 0.0022), g.start + (event.clientX - bounds.left) / g.width * g.win)
      } else if (Math.abs(event.deltaX) > Math.abs(event.deltaY)) {
        event.preventDefault()
        api.current.panBy(event.deltaX / g.width)
      }
    }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => el.removeEventListener('wheel', wheel)
  }, [])
  useEffect(() => { if (focusKey) focus(selected) }, [focusKey]) // eslint-disable-line react-hooks/exhaustive-deps

  function locate(event: ReactPointerEvent<HTMLDivElement>) {
    const bounds = event.currentTarget.getBoundingClientRect()
    const px = event.clientX - bounds.left, py = event.clientY - bounds.top
    const row = Math.floor(py / ROW)
    const at = start + px / width * win
    const span = visible.find(s => s.thread === threads[row]?.id && s.start_us <= at && s.end_us > at)
    setCursor(px)
    setHover(span && !drag.current?.moved ? { span, px, row } : null)
    return { px, bounds }
  }
  function onPointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return
    const bounds = event.currentTarget.getBoundingClientRect()
    drag.current = { x: event.clientX, left: bounds.left, start, mode: event.shiftKey ? 'select' : 'pan', moved: false }
    suppressClick.current = false
  }
  function onPointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    const { px } = locate(event)
    const d = drag.current
    if (!d) return
    const dx = event.clientX - d.x
    if (!d.moved && Math.abs(dx) > 3) {
      d.moved = true; suppressClick.current = true; setDragging(true); setHover(null)
      event.currentTarget.setPointerCapture(event.pointerId)
    }
    if (!d.moved) return
    if (d.mode === 'pan') setView(clamp(d.start - dx / width * win, win))
    else setSel([d.x - d.left, px])
  }
  function onPointerUp() {
    const d = drag.current
    drag.current = null; setDragging(false)
    if (d?.moved && d.mode === 'select' && sel) {
      const a = Math.max(0, Math.min(...sel)), b = Math.min(width, Math.max(...sel))
      if (b - a > 4) setView(clamp(start + a / width * win, (b - a) / width * win))
    }
    setSel(null)
  }
  function onKeyDown(event: ReactKeyboardEvent<HTMLDivElement>) {
    const actions: Record<string, () => void> = { '+': () => zoomAt(0.5), '=': () => zoomAt(0.5), '-': () => zoomAt(2), '_': () => zoomAt(2), '0': reset, ArrowLeft: () => panBy(-0.15), ArrowRight: () => panBy(0.15), f: () => focus(selected), '[': () => step(-1), ']': () => step(1) }
    const action = actions[event.key]
    if (action) { event.preventDefault(); action() }
  }

  const majorStep = niceStep(win / Math.max(2, width / 118))
  const ticks: number[] = []
  for (let i = Math.ceil(start / majorStep); i * majorStep <= end + 1e-6 && ticks.length < 60; i++) ticks.push(i * majorStep)
  const minor: number[] = []
  for (let i = Math.ceil(start / (majorStep / 5)); i * majorStep / 5 <= end && minor.length < 300; i++) minor.push(i * majorStep / 5)

  const minimap = useMemo(() => {
    const lane = Math.max(1.5, Math.min(5, (MINI_H - 10) / Math.max(1, report.threads.length)))
    return report.spans.filter(s => !['NANOSLEEP', 'RECEIVE', 'UNKNOWN'].includes(s.state)).map((s, i) => {
      const row = report.threads.findIndex(t => t.id === s.thread)
      if (row < 0) return null
      return <rect key={i} x={(s.start_us - origin) / duration * width} y={5 + row * (lane + 1)} width={Math.max(0.6, (s.end_us - s.start_us) / duration * width)} height={lane} fill={palette[s.state] || '#7183a5'} opacity={0.75} />
    })
  }, [report, width, origin, duration])
  function onMiniPointer(event: ReactPointerEvent<SVGSVGElement>) {
    if (event.type === 'pointerdown') event.currentTarget.setPointerCapture(event.pointerId)
    else if (!(event.buttons & 1)) return
    const bounds = event.currentTarget.getBoundingClientRect()
    const at = origin + (event.clientX - bounds.left) / bounds.width * duration
    setView(clamp(at - win / 2, win))
  }

  const cursorTs = cursor != null ? start + cursor / width * win : null
  const hoverThread = hover ? report.threads.find(t => t.id === hover.span.thread) : null
  const boosted = (s: Span, base: number | null) => s.priority != null && base != null && s.priority > base
  const windowLabel = time(win)

  return <section className="panel timeline-panel">
    <div className="panel-heading tl-heading">
      <div><h2>Thread timeline <span className="subtle-badge">{report.threads.length} threads</span><span className="subtle-badge mono">{report.spans.length} spans</span></h2><p>Follow the wait. Find the cause. <span className="kbd-hint">Drag to pan · <kbd>Ctrl</kbd>+wheel zoom · <kbd>Shift</kbd>+drag zoom to range</span></p></div>
      <div className="timeline-tools">
        <label className="search"><Search size={14} /><input aria-label="Filter threads" placeholder="Filter threads…" value={filter} onChange={e => setFilter(e.target.value)} /></label>
        {inversions.length > 0 && <div className="inv-nav" aria-label="Inversion navigator"><button className="icon-button" aria-label="Previous inversion" onClick={() => step(-1)}><ChevronLeft size={15} /></button><span><b>{invIndex >= 0 ? invIndex + 1 : '–'}</b>/{inversions.length} inversions</span><button className="icon-button" aria-label="Next inversion" onClick={() => step(1)}><ChevronRight size={15} /></button></div>}
        <div className="zoom-group">
          <button className="icon-button" aria-label="Zoom out" disabled={zoom <= 1.0001} onClick={() => zoomAt(2)}><ZoomOut size={15} /></button>
          <span className="zoom-label" title={`Visible window ${windowLabel}`}><b>{zoom < 10 ? zoom.toFixed(1) : zoom.toFixed(0)}×</b><small>{windowLabel}</small></span>
          <button className="icon-button" aria-label="Zoom in" disabled={win <= minWin + 1e-6} onClick={() => zoomAt(0.5)}><ZoomIn size={15} /></button>
        </div>
        <button className="icon-button" aria-label="Focus selected finding or reset view" title="Focus selected finding (F)" onClick={() => focus(selected)}><Focus size={15} /></button>
        <button className="icon-button" aria-label="Reset view" title="Fit capture (0)" disabled={zoom <= 1.0001} onClick={reset}><Maximize2 size={14} /></button>
      </div>
    </div>
    <div className="timeline-scroll"><div className="timeline-grid">
      <div className="tl-corner"><span>Overview</span><div className="axis-label">THREAD <span>PRI</span></div></div>
      <div className="tl-head">
        <svg className="minimap" width={width} height={MINI_H} role="slider" aria-label="Timeline overview" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round((start - origin) / duration * 100)} onPointerDown={onMiniPointer} onPointerMove={onMiniPointer}>
          <rect x="0" y="0" width={width} height={MINI_H} fill="#0c131b" />
          {minimap}
          {inversions.map(f => <rect key={f.id} x={(f.start_us! - origin) / duration * width} y={MINI_H - 4} width={Math.max(1, (f.end_us! - f.start_us!) / duration * width)} height="3" fill="#ff7b6e" opacity={selected?.id === f.id ? 1 : 0.6} />)}
          <rect x="0" y="0" width={Math.max(0, (start - origin) / duration * width)} height={MINI_H} fill="#05090ecc" />
          <rect x={(end - origin) / duration * width} y="0" width={Math.max(0, width - (end - origin) / duration * width)} height={MINI_H} fill="#05090ecc" />
          <rect className="minimap-window" x={(start - origin) / duration * width + 0.5} y="0.5" width={Math.max(3, win / duration * width - 1)} height={MINI_H - 1} rx="3" />
        </svg>
        <svg className="time-ruler" width={width} height={AXIS_H} aria-hidden="true">
          {minor.map(t => <line key={`m${t}`} x1={x(t)} x2={x(t)} y1={AXIS_H - 4} y2={AXIS_H} stroke="#2a3846" />)}
          {ticks.map(t => { const tx = x(t), flip = tx > width - 56; return <g key={t}><line x1={tx} x2={tx} y1={AXIS_H - 8} y2={AXIS_H} stroke="#3a4c5e" /><text x={flip ? tx - 5 : tx + 5} y={14} textAnchor={flip ? 'end' : 'start'} className="tick-text">{tickLabel(t, majorStep)}<tspan className="tick-unit"> ms</tspan></text></g> })}
          {inversions.filter(f => f.start_us! < end && f.end_us! > start).map(f => {
            const l = Math.max(0, x(f.start_us!)), r = Math.min(width, x(f.end_us!))
            const n = inversions.indexOf(f) + 1
            return <g key={f.id} className={`ruler-marker ${selected?.id === f.id ? 'active' : ''}`} onClick={() => { onSelect(f); focus(f) }}><rect x={l} y={21} width={Math.max(2, r - l)} height={13} rx="2.5" /><title>{f.title}</title>{r - l > 68 && <text x={l + 6} y={30.5}>INV {n} · {time(f.end_us! - f.start_us!)}</text>}</g>
          })}
          {selected && selected.kind !== 'priority_inversion' && selected.start_us != null && selected.end_us != null && selected.start_us < end && selected.end_us > start && (() => {
            const l = Math.max(0, x(selected.start_us)), r = Math.min(width, x(selected.end_us))
            return <g className="ruler-marker selected-range"><rect x={l} y={21} width={Math.max(2, r - l)} height={13} rx="2.5" />{r - l > 90 && <text x={l + 6} y={30.5}>{selected.kind.replace('_', ' ')} · {time(selected.end_us - selected.start_us)}</text>}</g>
          })()}
          {cursorTs != null && cursor != null && <g className="cursor-chip"><rect x={Math.min(width - 84, Math.max(0, cursor - 42))} y={1} width={84} height={16} rx="3" /><text x={Math.min(width - 42, Math.max(42, cursor))} y={12.5} textAnchor="middle">{(cursorTs / 1000).toFixed(3)} ms</text></g>}
        </svg>
      </div>
      <div className="thread-axis">{threads.map(t => {
        const role = roles[t.id]
        return <div key={t.id} className={`thread-name ${role ? `role-${role}` : ''} ${hover?.span.thread === t.id ? 'hovered' : ''}`} style={{ height: ROW }}>
          <div className="thread-dot" style={{ background: (t.base_priority ?? 0) >= 20 ? '#4fdcbc' : (t.base_priority ?? 0) >= 10 ? '#7aa7d8' : '#5f7590' }} />
          <div className="thread-text"><strong>{t.name}</strong><small>TID {t.id} · CPU {t.cpu ?? '?'}</small>{role && <span className={`role-chip ${role}`}>{ROLE_LABEL[role]}</span>}</div>
          <b className="pri-badge">P{t.base_priority ?? '?'}</b>
        </div>
      })}</div>
      <div ref={bodyRef} className={`tl-body ${dragging ? 'dragging' : ''}`} tabIndex={0} aria-label="Timeline canvas. Arrow keys pan, plus and minus zoom, 0 resets, F focuses the selected finding, brackets step through inversions." onKeyDown={onKeyDown} onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerUp} onPointerLeave={() => { if (!drag.current) { setHover(null); setCursor(null) } }} onDoubleClick={reset}>
        <svg role="img" aria-label="Thread state timeline with inversion highlights and IPC arrows" width={width} height={height}>
          <defs>
            <marker id="arrow-send" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#f0c27f" /></marker>
            <marker id="arrow-reply" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#6fe0c4" /></marker>
            <marker id="arrow-hl" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#ffffff" /></marker>
            <pattern id="inversion" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(40)"><line y2="8" stroke="#ff7b6e" strokeOpacity=".18" strokeWidth="3" /></pattern>
            <linearGradient id="boost" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="#c7a9ff" /><stop offset="1" stopColor="#8b6cf0" /></linearGradient>
          </defs>
          {threads.map((t, row) => <rect key={`bg${t.id}`} x="0" y={row * ROW} width={width} height={ROW} className={`row-bg ${roles[t.id] ? `role-${roles[t.id]}` : row % 2 ? 'odd' : ''} ${hover?.row === row ? 'hovered' : ''}`} />)}
          {ticks.map(t => <line key={`g${t}`} x1={x(t)} x2={x(t)} y1="0" y2={height} stroke="#1f2b37" />)}
          {threads.map((t, row) => <line key={`l${t.id}`} x1="0" x2={width} y1={(row + 1) * ROW - 0.5} y2={(row + 1) * ROW - 0.5} stroke="#1c2733" />)}
          {inversions.filter(f => f.start_us! < end && f.end_us! > start).map(f => {
            const l = Math.max(0, x(f.start_us!)), r = Math.min(width, x(f.end_us!))
            const active = selected?.id === f.id
            return <g key={f.id} onClick={() => { if (!suppressClick.current) onSelect(f) }} className={`inversion-highlight ${active ? 'active' : ''}`} tabIndex={0} role="button" aria-label={`Inspect ${f.title}`} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.stopPropagation(); onSelect(f) } }}>
              <rect x={l} y="1" width={Math.max(1, r - l)} height={height - 2} fill="url(#inversion)" />
              <rect x={l} y="1" width={Math.max(1, r - l)} height={height - 2} className="inv-frame" rx="3" />
              <title>{f.title}: {time(f.end_us! - f.start_us!)}</title>
            </g>
          })}
          {selected && selected.kind !== 'priority_inversion' && selected.kind !== 'deadline_miss' && selected.start_us != null && selected.end_us != null && selected.start_us < end && selected.end_us > start && <rect className="focus-band" x={Math.max(0, x(selected.start_us))} y="1" width={Math.max(1, Math.min(width, x(selected.end_us)) - Math.max(0, x(selected.start_us)))} height={height - 2} rx="3" />}
          {threads.map((t, row) => <g key={t.id}>
            {visible.filter(s => s.thread === t.id).map((s, i) => {
              const left = Math.max(0, x(s.start_us)), right = Math.min(width, x(s.end_us)), w = Math.max(0.75, right - left)
              const boost = boosted(s, t.base_priority)
              const label = `${s.state}${s.priority != null && s.priority !== t.base_priority ? ` ↑${s.priority}` : ''}`
              const full = `${label} · ${time(s.end_us - s.start_us)}`
              const text = w > full.length * 6.1 + 14 ? full : w > label.length * 6.1 + 12 ? label : null
              const y = row * ROW + BAR_Y
              const dim = s.state === 'NANOSLEEP' || s.state === 'RECEIVE' || s.state === 'UNKNOWN'
              return <g key={i} className="span">
                <rect x={left} y={y} width={w} height={BAR_H} rx={Math.min(3, w / 2)} fill={palette[s.state] || '#7183a5'} fillOpacity={dim ? 0.7 : s.state === 'RUNNING' ? 1 : 0.86} className={hover?.span === s ? 'span-hover' : ''} />
                {boost && <><rect x={left} y={y - 5} width={w} height={3} rx="1.5" fill="url(#boost)" />{w > 40 && <text x={left + 3} y={y - 8} className="boost-text">P{t.base_priority}→{s.priority}</text>}</>}
                {text && <text x={left + 7} y={y + 13.5} className={`span-text ${darkText.has(s.state) ? 'dark' : ''}`}>{text}</text>}
              </g>
            })}
          </g>)}
          {report.events.filter(e => e.event === 'job_release' && e.ts_us >= start && e.ts_us <= end).map((e, i) => {
            const row = rowOf(`${e.pid}:${e.tid}`)
            if (row < 0) return null
            const px = x(e.ts_us), y = row * ROW + BAR_Y + BAR_H
            return <path key={`r${i}`} d={`M ${px} ${y + 1} l 4 6 l -8 0 Z`} className="release-mark"><title>Job release {e.job_id ?? ''} · {time(e.ts_us)}</title></path>
          })}
          {report.events.filter(e => e.event === 'job_release' && e.deadline_us != null && e.deadline_us >= start && e.deadline_us <= end).map((e, i) => {
            const row = rowOf(`${e.pid}:${e.tid}`)
            if (row < 0) return null
            const px = x(e.deadline_us!), missed = missedJobs.has(e.job_id), y = row * ROW
            return <g key={`d${i}`} className={`deadline ${missed ? 'missed' : ''}`}><line x1={px} x2={px} y1={y + 9} y2={y + BAR_Y + BAR_H + 6} /><path d={`M ${px} ${y + 9} l 7 3 l -7 3 Z`} /><title>{missed ? 'Missed deadline' : 'Deadline'} {e.job_id ?? ''}: {time(e.deadline_us)}</title></g>
          })}
          {selected?.kind === 'deadline_miss' && (() => {
            const d = num(selected.evidence.deadline_us), c = num(selected.evidence.completion_us), row = rowOf(str(selected.evidence.thread) ?? selected.threads[0])
            if (d == null || c == null || row < 0 || c < start || d > end) return null
            const l = Math.max(0, x(d)), r = Math.min(width, x(c)), y = row * ROW + BAR_Y + BAR_H + 6
            return <g className="lateness"><rect x={l} y={row * ROW + BAR_Y - 2} width={Math.max(1, r - l)} height={BAR_H + 4} rx="3" className="lateness-box" /><path d={`M ${l} ${y} v 5 H ${r} v -5`} /><text x={(l + r) / 2} y={y + 13} textAnchor="middle">+{time(num(selected.evidence.lateness_us) ?? c - d)} late</text></g>
          })()}
          {arrows && report.ipc.filter(t => t.end_us >= start && t.start_us <= end).slice(0, 160).map((t, i) => {
            const a = rowOf(t.sender), b = rowOf(t.receiver)
            if (a < 0 || b < 0 || a === b) return null
            const down = b > a
            const hl = isWorst(t)
            const sx = x(t.start_us), rx = x(t.received_us ?? t.start_us)
            const y1 = a * ROW + BAR_Y + (down ? BAR_H : 0), y2 = b * ROW + BAR_Y + (down ? 0 : BAR_H)
            const bend = Math.max(10, Math.abs(y2 - y1) * 0.45)
            const send = `M ${sx} ${y1} C ${sx} ${y1 + (down ? bend : -bend)}, ${rx} ${y2 - (down ? bend : -bend)}, ${rx} ${y2 + (down ? -1 : 1)}`
            const ex = x(t.end_us)
            const ry1 = b * ROW + BAR_Y + (down ? 0 : BAR_H), ry2 = a * ROW + BAR_Y + (down ? BAR_H : 0)
            const rTs = t.received_us ?? t.start_us
            return <g key={`ipc${i}`} className={`ipc ${hl ? 'highlight' : ''}`}>
              {rTs >= start && t.start_us <= end && <path d={send} className="ipc-send" markerEnd={hl ? 'url(#arrow-hl)' : 'url(#arrow-send)'}><title>MsgSend {names.get(t.sender) ?? t.sender} → {names.get(t.receiver ?? '') ?? t.receiver} · {t.resource} · {time(t.latency_us)} end-to-end</title></path>}
              {!t.incomplete && t.end_us >= start && t.end_us <= end && <path d={`M ${ex} ${ry1} C ${ex + 10} ${(ry1 + ry2) / 2}, ${ex + 10} ${(ry1 + ry2) / 2}, ${ex} ${ry2 + (down ? 1 : -1)}`} className="ipc-reply" markerEnd={hl ? 'url(#arrow-hl)' : 'url(#arrow-reply)'}><title>MsgReply {names.get(t.receiver ?? '') ?? t.receiver} → {names.get(t.sender) ?? t.sender} · {t.resource}</title></path>}
            </g>
          })}
          {report.events.filter(e => e.event === 'priority' && e.ts_us >= start && e.ts_us <= end).map((e, i) => {
            const row = rowOf(`${e.pid}:${e.tid}`)
            if (row < 0) return null
            const px = x(e.ts_us), y = row * ROW + 6
            return <path key={`p${i}`} d={`M ${px} ${y} l 4.5 4.5 l -4.5 4.5 l -4.5 -4.5 Z`} className="priority-mark"><title>Effective priority → {e.priority} at {time(e.ts_us)}</title></path>
          })}
          {cursor != null && !dragging && <line className="crosshair" x1={cursor} x2={cursor} y1="0" y2={height} />}
          {sel && <rect className="brush" x={Math.min(...sel)} y="0" width={Math.abs(sel[1] - sel[0])} height={height} />}
        </svg>
        {hover && hoverThread && <div className="tl-tooltip" style={{ left: hover.px > width - 252 ? Math.max(8, hover.px - 236) : Math.min(width - 236, hover.px + 14), top: hover.row >= threads.length - 2 ? Math.max(6, hover.row * ROW - 82) : hover.row * ROW + BAR_Y + BAR_H + 8 }}>
          <div className="tt-head"><i style={{ background: palette[hover.span.state] || '#7183a5' }} /><strong>{hoverThread.name}</strong><span>{hover.span.state}</span></div>
          <dl>
            <dt>Duration</dt><dd>{time(hover.span.end_us - hover.span.start_us)}</dd>
            <dt>Window</dt><dd>{(hover.span.start_us / 1000).toFixed(3)} → {(hover.span.end_us / 1000).toFixed(3)} ms</dd>
            <dt>Priority</dt><dd>{boosted(hover.span, hoverThread.base_priority) ? <span className="boost-val">P{hoverThread.base_priority} → P{hover.span.priority} boosted</span> : `P${hover.span.priority ?? hoverThread.base_priority ?? '?'}`}</dd>
            <dt>CPU</dt><dd>{hover.span.cpu ?? hoverThread.cpu ?? '?'}</dd>
          </dl>
        </div>}
        {threads.length === 0 && <p className="empty tl-empty">No threads match this filter.</p>}
      </div>
    </div></div>
    <div className="timeline-footer"><div className="legend">{states.map(s => <span key={s}><i style={{ background: palette[s] }} />{s === 'NANOSLEEP' ? 'Sleep / idle' : s.charAt(0) + s.slice(1).toLowerCase()}</span>)}<span><i className="hatch" />Inversion</span><span><i className="boost-swatch" />Priority boost</span><span><i style={{ background: '#c0a5ff', transform: 'rotate(45deg) scale(.85)' }} />Priority change</span><span><i className="deadline-swatch" />Deadline</span><span><i className="send-swatch" />MsgSend</span><span><i className="reply-swatch" />MsgReply</span></div>
      <label className="check-label"><input type="checkbox" checked={arrows} onChange={e => setArrows(e.target.checked)} />IPC arrows</label></div>
    <div className="pan-controls"><button className="icon-button" aria-label="Pan left" disabled={zoom <= 1.0001 || start <= origin} onClick={() => panBy(-0.15)}><ArrowLeft size={13} /></button><input aria-label="Pan timeline" type="range" min="0" max="1" step=".001" disabled={zoom <= 1.0001} value={win >= duration ? 0 : (start - origin) / (duration - win)} onChange={e => setView(clamp(origin + Number(e.target.value) * (duration - win), win))} /><button className="icon-button" aria-label="Pan right" disabled={zoom <= 1.0001 || end >= origin + duration} onClick={() => panBy(0.15)}><ArrowRight size={13} /></button><span className="mono view-range">{(start / 1000).toFixed(3)} – {(end / 1000).toFixed(3)} ms</span><span className="hover-readout">{hover ? `${names.get(hover.span.thread) ?? hover.span.thread} · ${hover.span.state} · effective priority ${hover.span.priority ?? '?'} · ${time(hover.span.end_us - hover.span.start_us)}` : 'Hover a state for details · click a shaded span to inspect the inversion · double-click to fit'}</span></div>
  </section>
}
