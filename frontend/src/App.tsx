import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Activity, ArrowDownToLine, ArrowRight, BookOpen, Braces, Check, CheckCircle2, ChevronDown, ChevronRight, CircleHelp, Clock3, Cpu, Crosshair, FileCode2, FolderOpen, GitBranch, Layers3, Loader2, LockKeyhole, Play, Radio, RefreshCw, ShieldCheck, Sparkles, Terminal, TriangleAlert, Upload, Waves, X, Zap } from 'lucide-react'
import type { Boot, Demo, Finding, Recommendation, Report } from './types'
import { download, request, time } from './api'
import Timeline, { findingRoles, palette } from './Timeline'

type Tab = 'timeline' | 'boot' | 'recommendations'
type Severity = 'all' | 'error' | 'warning' | 'info'
function errorText(error: unknown) { return error instanceof Error ? error.message : 'Request failed' }
function Tag({ children, color = '' }: { children: React.ReactNode; color?: string }) { return <span className={`tag ${color}`}>{children}</span> }
const num = (v: unknown) => (typeof v === 'number' ? v : null)
const str = (v: unknown) => (typeof v === 'string' ? v : null)
function KindIcon({ kind, size = 15 }: { kind: string; size?: number }) {
  if (kind === 'priority_inversion') return <GitBranch size={size} />
  if (kind === 'deadline_miss') return <Clock3 size={size} />
  if (kind === 'ipc_bottleneck') return <Radio size={size} />
  if (kind === 'cpu_imbalance') return <Cpu size={size} />
  if (kind.startsWith('boot')) return <Layers3 size={size} />
  return <TriangleAlert size={size} />
}
const kindLabel = (kind: string) => kind.replace(/^boot_/, 'boot ').replaceAll('_', ' ')

function Findings({ findings, selected, onSelect }: { findings: Finding[]; selected: Finding | null; onSelect: (f: Finding) => void }) {
  const [filter, setFilter] = useState<Severity>('all')
  const counts = { all: findings.length, error: 0, warning: 0, info: 0 }
  findings.forEach(f => { counts[f.severity] += 1 })
  const visible = findings.filter(f => filter === 'all' || f.severity === filter)
  return <section className="panel findings-panel"><div className="panel-heading"><div><h2>Findings <span className="subtle-badge">{findings.length}</span></h2><p>Evidence first. Action next.</p></div>
    <div className="segmented" role="radiogroup" aria-label="Filter findings">{(['all', 'error', 'warning', 'info'] as Severity[]).map(s => <button key={s} role="radio" aria-checked={filter === s} className={`${filter === s ? 'active' : ''} sev-${s}`} onClick={() => setFilter(s)}>{s === 'all' ? 'All' : s === 'error' ? 'Errors' : s === 'warning' ? 'Warnings' : 'Info'}<span>{counts[s]}</span></button>)}</div></div>
    <div className="finding-list">{visible.map(f => <button key={f.id} className={`finding sev-${f.severity} ${selected?.id === f.id ? 'selected' : ''}`} onClick={() => onSelect(f)}><span className={`severity-icon ${f.severity}`}><KindIcon kind={f.kind} /></span><div><div className="finding-title"><strong>{f.title}</strong></div><p>{f.detail}</p><span className="finding-meta"><span className="kind-chip">{kindLabel(f.kind)}</span>{f.start_us != null ? <>{time(f.start_us)} → {time(f.end_us)}{f.end_us != null && <b>{time(f.end_us - f.start_us)}</b>}</> : `Build line ${String(f.evidence.line ?? '—')}`}<span>{f.id}</span></span></div><ChevronRight size={15} /></button>)}{visible.length === 0 && <div className="empty success"><CheckCircle2 size={28} /><strong>No findings at this severity</strong><span>Review capture coverage before declaring a regression pass.</span></div>}</div>
  </section>
}

function CausalChain({ finding, report }: { finding: Finding; report: Report }) {
  const thread = (id: string) => report.threads.find(t => t.id === id)
  const ev = finding.evidence
  const chain = Array.isArray(ev.chain) ? ev.chain.filter((c): c is string => typeof c === 'string') : []
  const interferer = str(ev.interferer)
  const roles = findingRoles(finding)
  const label: Record<string, string> = { victim: 'Victim', waiting: 'Blocked server', holder: 'Starved holder', interferer: 'Interferer' }
  const link = (a: string, b: string) => report.ipc.find(t => t.sender === a && t.receiver === b && t.start_us <= (finding.end_us ?? Infinity) && t.end_us >= (finding.start_us ?? -Infinity))
  const holder = chain.length ? thread(chain[chain.length - 1]) : undefined
  const victim = chain.length ? thread(chain[0]) : undefined
  const intr = interferer ? thread(interferer) : undefined
  const node = (id: string) => {
    const t = thread(id), role = roles[id]
    return <div className={`chain-node role-${role}`}><span className={`role-chip ${role}`}>{label[role] ?? role}</span><div className="chain-main"><strong>{t?.name ?? id}</strong><small className="mono">TID {id} · CPU {t?.cpu ?? '?'}</small></div><b className="pri-badge">P{t?.base_priority ?? '?'}</b></div>
  }
  return <div className="causal-graph">
    {chain.map((id, i) => <div key={id}>{node(id)}{i < chain.length - 1 && (() => { const t = link(id, chain[i + 1]); return <div className="chain-link"><span className="link-line" /><span className="link-label"><ArrowRight size={11} />{t ? <>MsgSend <b>{t.resource}</b> · blocked {time(t.latency_us)}</> : 'waits on'}</span></div> })()}</div>)}
    {intr && <><div className="chain-link preempt"><span className="link-line" /><span className="link-label"><Zap size={11} />preempted on CPU {String(ev.cpu ?? '?')} for {time(num(ev.interference_us))}</span></div>{node(intr.id)}</>}
    {holder && victim && intr && <p className="causal-callout"><TriangleAlert size={13} /><span><b>P{intr.base_priority} {intr.name}</b> outranks the <b>P{holder.base_priority}</b> holder, so <b>P{victim.base_priority} {victim.name}</b> waits behind lower-priority work.</span></p>}
  </div>
}

function DeadlineBar({ finding }: { finding: Finding }) {
  const r = num(finding.evidence.release_us), d = num(finding.evidence.deadline_us), c = num(finding.evidence.completion_us)
  if (r == null || d == null || c == null) return null
  const total = Math.max(c, d) - r || 1
  return <div className="deadline-bar"><div className="db-track"><i className="db-budget" style={{ width: `${(d - r) / total * 100}%` }} /><i className="db-late" style={{ left: `${(d - r) / total * 100}%`, width: `${Math.max(0, c - d) / total * 100}%` }} /><span className="db-flag" style={{ left: `${(d - r) / total * 100}%` }} /></div><div className="db-labels mono"><span>release {time(r)}</span><span>deadline {time(d)}</span><span className="red-text">done {time(c)}</span></div></div>
}

function FindingDetail({ finding, report, onLocate, onOpenBoot }: { finding: Finding | null; report: Report; onLocate: () => void; onOpenBoot: () => void }) {
  const stats: [string, string][] = []
  if (finding) {
    const ev = finding.evidence
    if (finding.start_us != null && finding.end_us != null) stats.push(['Window', time(finding.end_us - finding.start_us)])
    if (num(ev.interference_us) != null) stats.push(['Interference', time(num(ev.interference_us))])
    if (num(ev.response_us) != null) stats.push(['Response', time(num(ev.response_us))])
    if (num(ev.lateness_us) != null) stats.push(['Lateness', `+${time(num(ev.lateness_us))}`])
    if (num(ev.slow_count) != null) stats.push(['Slow calls', String(ev.slow_count)])
    if (ev.worst && typeof ev.worst === 'object') stats.push(['Worst wait', time(num((ev.worst as Record<string, unknown>).latency_us))])
    if (num(ev.line) != null) stats.push(['Build line', String(ev.line)])
    if (num(ev.imbalance) != null) stats.push(['Imbalance', `${((num(ev.imbalance) ?? 0) * 100).toFixed(1)}%`])
    if (ev.cpu != null && stats.length < 4) stats.push(['CPU', String(ev.cpu)])
  }
  return <section className="panel detail-panel"><div className="panel-heading"><h2><GitBranch size={16} /> Causal analysis</h2>{finding && (finding.start_us != null ? <button className="button secondary small" onClick={onLocate}><Crosshair size={13} />Locate in timeline</button> : finding.kind.startsWith('boot') ? <button className="button secondary small" onClick={onOpenBoot}><Layers3 size={13} />Open in IFS inspector</button> : null)}</div>{finding ? <div className="detail-content"><div className="flex items-center gap-2"><Tag color={finding.severity === 'error' ? 'red' : finding.severity === 'warning' ? 'amber' : ''}>{finding.severity}</Tag><span className="kind-chip">{kindLabel(finding.kind)}</span><span className="mono muted detail-id">{finding.id}</span></div><h3>{finding.title}</h3><p>{finding.detail}</p>
    {stats.length > 0 && <div className="stat-grid">{stats.slice(0, 4).map(([k, v]) => <div key={k}><span>{k}</span><b className="mono">{v}</b></div>)}</div>}
    {finding.kind === 'priority_inversion' ? <CausalChain finding={finding} report={report} /> : finding.kind === 'deadline_miss' ? <DeadlineBar finding={finding} /> : finding.threads.length > 0 && <div className="chain">{finding.threads.map((t, i) => <span key={`${t}-${i}`}><b>{report.threads.find(th => th.id === t)?.name ?? t}</b>{i < finding.threads.length - 1 && <ArrowRight size={12} />}</span>)}</div>}
    <div className="fix-box"><h4><Sparkles size={14} /> Recommended fix</h4><p>{finding.recommendation}</p></div><details><summary>Inspect raw evidence</summary><pre>{JSON.stringify(finding.evidence, null, 2)}</pre></details></div> : <div className="empty"><ShieldCheck size={26} /><strong>No hazard selected</strong><span>Select a finding or a highlighted timeline span to inspect the evidence.</span></div>}</section>
}

function CoreLoad({ report }: { report: Report }) {
  return <section className="panel core-panel"><div className="panel-heading"><h2><Cpu size={16} /> Core distribution</h2><Tag>{report.metrics.cpu_utilization.length} cores · imbalance {(report.metrics.cpu_imbalance * 100).toFixed(0)}%</Tag></div><div className="core-content">{report.metrics.cpu_utilization.map((v, i) => <div className="core-row" key={i}><span className="mono">CPU {i}</span><div className="meter"><i style={{ width: `${v * 100}%`, background: v > .7 ? 'linear-gradient(90deg,#c98a4b,#f0b968)' : 'linear-gradient(90deg,#2aa58c,#4fdcbc)' }} /><em style={{ left: '70%' }} /></div><b>{report.metrics.cpu_state_coverage ? <>{(v * 100).toFixed(1)}<small>%</small></> : '—'}</b></div>)}<p><span className="tiny-dot" />{report.metrics.cpu_state_coverage ? 'Observed running time / capture window. Marker at 70% load. Unobserved time is not attributed.' : 'No CPU states in this capture. Scheduling coverage is unknown.'}</p></div></section>
}

const LINE = 20
function CodeEditor({ value, onChange, marks, active, label, className = '' }: { value: string; onChange: (s: string) => void; marks: Set<number>; active: number | null; label: string; className?: string }) {
  const area = useRef<HTMLTextAreaElement>(null)
  const [scroll, setScroll] = useState(0)
  const lines = Math.max(1, value.split('\n').length)
  useEffect(() => { if (active && area.current) area.current.scrollTop = Math.max(0, (active - 5) * LINE) }, [active])
  return <div className={`code-wrap ${className}`}>
    <div className="gutter" aria-hidden="true"><div style={{ transform: `translateY(${-scroll}px)` }}>{Array.from({ length: lines }, (_, i) => <span key={i} className={`${marks.has(i + 1) ? 'mark' : ''} ${active === i + 1 ? 'active' : ''}`}>{i + 1}</span>)}</div></div>
    {active != null && <div className="active-line" style={{ top: 16 + (active - 1) * LINE - scroll }} />}
    {[...marks].map(m => <div key={m} className="mark-line" style={{ top: 16 + (m - 1) * LINE - scroll }} />)}
    <textarea ref={area} className="code-editor" aria-label={label} spellCheck={false} wrap="off" value={value} onChange={e => onChange(e.target.value)} onScroll={e => setScroll(e.currentTarget.scrollTop)} />
  </div>
}

function BootInspector({ boot, text, setText, manifest, setManifest, onUpdate, onError, initialLine }: { boot: Boot | null; text: string; setText: (s: string) => void; manifest: Record<string, unknown> | null; setManifest: (m: Record<string, unknown>) => void; onUpdate: (b: Boot) => void; onError: (s: string) => void; initialLine?: number | null }) {
  const [busy, setBusy] = useState(false)
  const [activeLine, setActiveLine] = useState<number | null>(initialLine ?? null)
  const [showManifest, setShowManifest] = useState(false)
  const [manifestText, setManifestText] = useState(JSON.stringify(manifest || {}, null, 2))
  useEffect(() => { if (initialLine != null) setActiveLine(initialLine) }, [initialLine])
  async function inspect() {
    setBusy(true)
    try {
      const parsed = JSON.parse(manifestText) as Record<string, unknown>
      const data = await request<Boot>('/api/boot', { build_text: text, manifest: parsed })
      setManifest(parsed); onUpdate(data)
    } catch (error) { onError(errorText(error)) } finally { setBusy(false) }
  }
  async function upload(file?: File) {
    if (!file) return
    if (file.size > 1024 * 1024) { onError('Buildfile exceeds 1 MiB'); return }
    setText(await file.text())
  }
  const marks = useMemo(() => new Set((boot?.findings ?? []).map(f => num(f.evidence.line)).filter((l): l is number => l != null)), [boot])
  const steps = useMemo(() => [...(boot?.commands ?? []).map(c => ({ kind: 'cmd' as const, line: c.line, cmd: c })), ...(boot?.waits ?? []).map(w => ({ kind: 'wait' as const, line: w.line, wait: w }))].sort((a, b) => a.line - b.line), [boot])
  const types = useMemo(() => { const m = new Map<string, number>(); boot?.entries.forEach(e => m.set(e.type, (m.get(e.type) ?? 0) + 1)); return [...m] }, [boot])
  return <div className="boot-layout"><section className="panel boot-editor"><div className="panel-heading"><div><h2><FileCode2 size={16} /> IFS build script</h2><p>Static inspection · scripts are never executed{marks.size > 0 && <> · <span className="amber-text">{marks.size} flagged lines</span></>}</p></div><label className="button secondary small"><Upload size={14} />Open .build<input type="file" className="sr-only" accept=".build,.txt" onChange={e => void upload(e.target.files?.[0])} /></label></div><CodeEditor value={text} onChange={setText} marks={marks} active={activeLine} label="IFS build script" /><div className="editor-footer"><button className="text-button" onClick={() => setShowManifest(v => !v)}><Braces size={14} />{showManifest ? 'Hide' : 'Edit'} dependency manifest</button><span className="editor-stats mono">{text.split('\n').length} lines · {boot?.coverage.manifest_entries ?? 0} manifest entries</span><button className="button primary small" disabled={busy || !text.trim()} onClick={() => void inspect()}>{busy ? <Loader2 size={14} className="spin" /> : <Play size={14} />}Inspect image</button></div>{showManifest && <div className="manifest-editor"><p>Explicit ELF DT_NEEDED + service contracts. No dependencies are guessed.</p><textarea aria-label="Dependency manifest JSON" className="code-editor plain" value={manifestText} onChange={e => setManifestText(e.target.value)} /></div>}</section>
    <div className="boot-results"><section className="panel"><div className="panel-heading"><div><h2><Layers3 size={16} /> Boot sequence</h2><p>Startup order with waitfor gates and declared providers</p></div><Tag>{boot?.commands.length ?? 0} commands · {boot?.waits.length ?? 0} waits</Tag></div><div className="boot-sequence">{steps.map((s, i) => {
      const flagged = boot!.findings.some(f => f.evidence.line === s.line)
      if (s.kind === 'wait') return <button key={`w${i}`} className={`boot-step wait ${flagged ? 'flagged' : ''} ${activeLine === s.line ? 'active' : ''}`} onClick={() => setActiveLine(s.line)}><span className="line-number">{String(s.line).padStart(2, '0')}</span><span className="step-node" /><span className="step-body"><strong><Clock3 size={12} />waitfor <code>{s.wait.resource}</code></strong><small>timeout {s.wait.timeout}s · provider {s.wait.provider_lines.length ? `line ${s.wait.provider_lines.join(', ')}` : 'not declared'}{s.wait.provider_lines.some(p => p > s.line) && <b className="red-text"> · provider starts later</b>}</small></span>{flagged ? <TriangleAlert size={15} className="amber-text" /> : <Check size={15} className="green-text" />}</button>
      return <button key={`c${i}`} className={`boot-step ${flagged ? 'flagged' : ''} ${activeLine === s.line ? 'active' : ''}`} onClick={() => setActiveLine(s.line)}><span className="line-number">{String(s.line).padStart(2, '0')}</span><span className="step-node" /><span className="step-body"><strong>{s.cmd.executable}{s.cmd.background && <em className="bg-chip">&amp; bg</em>}</strong><small>{s.cmd.command}</small></span>{flagged ? <TriangleAlert size={15} className="amber-text" /> : <Check size={15} className="green-text" />}</button>
    })}{!boot && <p className="empty">Load a buildfile to inspect boot ordering.</p>}</div></section>
      <section className="panel"><div className="panel-heading"><h2><FolderOpen size={16} /> Image contents</h2><div className="flex flex-wrap gap-2 justify-end">{types.map(([t, n]) => <Tag key={t}>{t} · {n}</Tag>)}<Tag color="green">{boot?.coverage.verified_binaries.length ?? 0} verified</Tag></div></div><div className="image-files">{boot?.entries.map((entry, i) => <button key={i} className={activeLine === entry.line ? 'active' : ''} onClick={() => setActiveLine(entry.line)}><FileCode2 size={13} /><span className="mono">{entry.path}</span>{boot.coverage.verified_binaries.includes(entry.path.split('/').pop() ?? '') && <Check size={12} className="green-text" />}<Tag>{entry.type}{entry.optional ? ' · optional' : ''}</Tag></button>)}</div></section>
    </div>
    {boot && <section className="panel boot-issues"><div className="panel-heading"><h2><TriangleAlert size={16} /> Boot diagnostics</h2><Tag color={boot.findings.length ? 'amber' : 'green'}>{boot.findings.length} findings</Tag></div><div className="boot-issue-grid">{boot.findings.map(f => <button className={`boot-issue ${activeLine === f.evidence.line ? 'active' : ''}`} key={f.id} onClick={() => setActiveLine(num(f.evidence.line))}><span className={`severity-icon ${f.severity}`}><KindIcon kind={f.kind} /></span><div><strong>{f.title}</strong><p><span className="mono line-ref">L{String(f.evidence.line)}</span>{f.detail}</p><p className="fix-line"><Sparkles size={12} />{f.recommendation}</p></div></button>)}</div>{boot.findings.length === 0 && <p className="empty success">Declared boot dependencies are satisfied.</p>}{boot.warnings.map((w, i) => <p className="coverage-warning" key={i}><CircleHelp size={13} />{w}</p>)}</section>}
  </div>
}

function Recommendations({ report, onError, onJump }: { report: Report; onError: (e: string) => void; onJump: (id: string) => void }) {
  const [result, setResult] = useState<Recommendation | null>(null)
  const [key, setKey] = useState('')
  const [baseUrl, setBaseUrl] = useState('https://api.openai.com/v1')
  const [model, setModel] = useState('gpt-4.1-mini')
  const [busy, setBusy] = useState(false)
  useEffect(() => { void request<Recommendation>('/api/recommend', { report }).then(setResult).catch(e => onError(errorText(e))) }, [report, onError])
  async function ask() {
    setBusy(true)
    try { setResult(await request<Recommendation>('/api/recommend', { report, api_key: key, base_url: baseUrl, model })) }
    catch (e) { onError(errorText(e)) } finally { setBusy(false); setKey('') }
  }
  return <div className="recommend-layout"><section className="panel"><div className="panel-heading"><div><h2><ShieldCheck size={17} /> Deterministic fix plan</h2><p>Reproducible recommendations linked to observed findings</p></div><Tag color="green">Offline ready</Tag></div><div className="rule-list">{result?.rules.map((r, i) => <div className={`rule sev-${r.severity}`} key={r.kind}><span className="rule-number">{String(i + 1).padStart(2, '0')}</span><div><div className="rule-head"><h3><KindIcon kind={r.kind} size={14} />{r.kind.replaceAll('_', ' ')}</h3><Tag color={r.severity === 'error' ? 'red' : r.severity === 'warning' ? 'amber' : ''}>{r.severity}</Tag></div><p>{r.action}</p><div className="flex flex-wrap gap-2">{r.finding_ids.map(id => <button key={id} className="finding-chip" onClick={() => onJump(id)}>{id}<ArrowRight size={10} /></button>)}</div></div></div>)}{result?.rules.length === 0 && <p className="empty success">No observed hazard requires a fix. Check capture coverage and regression budgets.</p>}{!result && <p className="empty"><Loader2 size={20} className="spin" />Building fix plan…</p>}</div></section>
    <section className="panel byok-panel"><div className="panel-heading"><h2><Sparkles size={17} /> Ask your model</h2><Tag>BYOK</Tag></div><form className="byok-content" onSubmit={e => { e.preventDefault(); if (key && model && !busy) void ask() }}><p>Send a bounded diagnostic summary to an OpenAI-compatible provider you choose. Your key is used for this request, then cleared.</p><label>Provider base URL<input value={baseUrl} onChange={e => setBaseUrl(e.target.value)} placeholder="https://provider.example/v1" /></label><label>Model<input value={model} onChange={e => setModel(e.target.value)} /></label><label>API key<input type="password" autoComplete="off" value={key} onChange={e => setKey(e.target.value)} placeholder="Your key stays in memory" /></label><p className="privacy"><LockKeyhole size={13} />No raw traces or buildfiles are sent. AI output is advisory and cannot change the report.</p><button type="submit" className="button primary" disabled={busy || !key || !model}>{busy ? <Loader2 size={15} className="spin" /> : <Sparkles size={15} />}Explain findings</button>{result?.warning && <p className="coverage-warning">{result.warning}</p>}{result?.ai_text && <div className="ai-response"><Tag color="purple">AI-assisted · verify before applying</Tag><p>{result.ai_text}</p></div>}</form></section></div>
}

function MetricCards({ report }: { report: Report }) {
  const m = report.metrics
  const inv = report.findings.filter(f => f.kind === 'priority_inversion' && f.start_us != null && f.end_us != null)
  const pct = (us: number) => `${(us - report.start_us) / Math.max(report.duration_us, 1) * 100}%`
  const q = [['p50', m.response.p50_us], ['p95', m.response.p95_us], ['p99', m.response.p99_us]] as const
  const qMax = Math.max(1, ...q.map(([, v]) => v ?? 0))
  const lat = report.ipc.slice(-28)
  const latMax = Math.max(1, ...lat.map(t => t.latency_us))
  const ipcSlow = report.findings.some(f => f.kind === 'ipc_bottleneck') || (m.max_ipc_us ?? 0) > 2000
  return <div className="metrics-grid">
    <div className={`metric-card ${m.inversion_count ? 'tone-red' : 'tone-green'}`}><div className="metric-label">Priority inversions <GitBranch size={15} /></div><div className={`metric-value ${m.inversion_count ? 'red-text' : 'green-text'}`}>{m.inversion_count}<Tag color={m.inversion_count ? 'red' : 'green'}>{m.inversion_count ? 'Action required' : 'Clear'}</Tag></div><p>Observed lower-priority interference</p><div className={`capture-strip ${m.inversion_count ? '' : 'clean'}`} title="Inversion spans across the capture">{inv.map(f => <i key={f.id} style={{ left: pct(f.start_us!), width: `calc(${pct(f.end_us!)} - ${pct(f.start_us!)})` }} />)}</div></div>
    <div className={`metric-card ${m.deadline_misses ? 'tone-red' : 'tone-green'}`}><div className="metric-label">Deadline misses <Clock3 size={15} /></div><div className={`metric-value ${m.deadline_misses ? 'red-text' : 'green-text'}`}>{m.deadline_misses}<span className="metric-denominator">/ {m.job_count} jobs</span></div><p>{m.completed_jobs} jobs completed · explicit deadlines</p>{m.job_count > 0 ? <div className="job-dots">{Array.from({ length: Math.min(m.job_count, 16) }, (_, i) => <i key={i} className={i < m.deadline_misses ? 'miss' : ''} />)}</div> : <div className="metric-note">No explicit job markers in capture</div>}</div>
    <div className="metric-card"><div className="metric-label">p99 response time <Waves size={15} /></div><div className="metric-value">{time(m.response.p99_us)}</div><div className="quantiles">{q.map(([k, v]) => <div key={k}><span>{k}</span><i><em style={{ width: `${(v ?? 0) / qMax * 100}%` }} /></i><b className="mono">{time(v)}</b></div>)}</div><div className="metric-note">p99 jitter <b>{time(m.jitter.p99_us)}</b><CircleHelp size={12}><title>Absolute deviation from each thread's median response time</title></CircleHelp></div></div>
    <div className={`metric-card ${ipcSlow ? 'tone-amber' : 'tone-green'}`}><div className="metric-label">Longest IPC wait <Radio size={15} /></div><div className={`metric-value ${ipcSlow ? 'amber-text' : 'green-text'}`}>{time(m.max_ipc_us)}</div><p>MsgSend → MsgReply · end-to-end wait</p><div className="metric-note"><span className={`tiny-dot ${ipcSlow ? 'amber-dot' : ''}`} />{report.ipc.length} observed transactions</div><div className="ipc-bars" title="IPC latency per transaction">{lat.map((t, i) => <i key={i} style={{ height: `${Math.max(10, t.latency_us / latMax * 100)}%`, background: ipcSlow && t.latency_us >= latMax * 0.6 ? '#f0b968' : '#4fdcbc' }} />)}</div></div>
  </div>
}

export default function App() {
  const [report, setReport] = useState<Report | null>(null)
  const [tab, setTab] = useState<Tab>('timeline')
  const [mode, setMode] = useState('broken')
  const [selected, setSelected] = useState<Finding | null>(null)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [build, setBuild] = useState('')
  const [manifest, setManifest] = useState<Record<string, unknown> | null>(null)
  const [uploadOpen, setUploadOpen] = useState(false)
  const [traceText, setTraceText] = useState('')
  const [filename, setFilename] = useState('')
  const [traceFormat, setTraceFormat] = useState('auto')
  const [cycles, setCycles] = useState('')
  const [help, setHelp] = useState(false)
  const [focusKey, setFocusKey] = useState(0)
  const latest = useRef(0)
  const timelineAnchor = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const close = (event: KeyboardEvent) => { if (event.key === 'Escape') { setUploadOpen(false); setHelp(false) } }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [])

  async function loadDemo(next = 'broken', signal?: AbortSignal) {
    const version = ++latest.current
    setBusy(true); setError('')
    try {
      const data = await request<Demo>(`/api/demo?mode=${next}`, undefined, signal)
      if (version !== latest.current) return
      setReport(data.report); setBuild(data.build_text); setManifest(data.manifest)
      setMode(next); setFocusKey(0); setSelected(data.report.findings.find(f => f.kind === 'priority_inversion') || data.report.findings[0] || null)
    } catch (e) { if (!(e instanceof DOMException && e.name === 'AbortError')) setError(`Could not reach the analyzer. Run qnx-pulse serve --frontend frontend/dist on port 8765. ${errorText(e)}`) }
    finally { if (version === latest.current) setBusy(false) }
  }
  useEffect(() => { const controller = new AbortController(); void loadDemo('broken', controller.signal); return () => controller.abort() }, [])

  async function upload(file?: File) {
    if (!file) return
    if (file.size > 16 * 1024 * 1024) { setError('Trace exceeds 16 MiB. Filter or split the capture.'); return }
    const bytes = await file.arrayBuffer()
    try { setTraceText(new TextDecoder('utf-8', { fatal: true }).decode(bytes)); setFilename(file.name) }
    catch { setError('Binary .kev must first be decoded with qnx-pulse import-kev and QNX traceprinter.'); setTraceText(''); setFilename('') }
  }
  async function analyzeUpload() {
    setBusy(true); setError('')
    try {
      const data = await request<Report>('/api/analyze', { trace_text: traceText, format: traceFormat, ...(cycles ? { cycles_per_sec: Number(cycles) } : {}) })
      setReport(data); setSelected(data.findings[0] || null); setMode('uploaded'); setBuild(''); setManifest(null); setUploadOpen(false); setTab('timeline')
    } catch (e) { setError(errorText(e)) } finally { setBusy(false) }
  }
  function updateBoot(boot: Boot) {
    if (!report) return
    const findings = [...report.findings.filter(f => !f.kind.startsWith('boot_')), ...boot.findings]
    setReport({ ...report, boot, findings }); setSelected(findings[0] || null)
  }
  function locate() {
    setTab('timeline'); setFocusKey(k => k + 1)
    requestAnimationFrame(() => timelineAnchor.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
  }
  const jump = useCallback((id: string) => {
    const f = report?.findings.find(x => x.id === id)
    if (!f) return
    setSelected(f)
    if (f.kind.startsWith('boot')) setTab('boot')
    else { setTab('timeline'); if (f.start_us != null) setFocusKey(k => k + 1) }
  }, [report])
  const errors = report?.findings.filter(f => f.severity === 'error').length || 0
  const warnings = report?.findings.filter(f => f.severity === 'warning').length || 0
  const sessionName = mode === 'uploaded' ? filename : `priority-inversion-${mode}.trace`
  return <div className="app-shell"><aside className="rail"><a className="brand-icon" href="#" aria-label="QNX-Pulse home" onClick={e => { e.preventDefault(); setTab('timeline') }}><Activity size={22} /></a><div className="rail-items"><button className={tab === 'timeline' ? 'active' : ''} aria-label="Timeline" title="Scheduling timeline" onClick={() => setTab('timeline')}><Waves size={20} /></button><button className={tab === 'boot' ? 'active' : ''} aria-label="IFS inspector" title="IFS boot inspector" onClick={() => setTab('boot')}><Layers3 size={20} /></button><button className={tab === 'recommendations' ? 'active' : ''} aria-label="Fix recommendations" title="Fix recommendations" onClick={() => setTab('recommendations')}><Sparkles size={20} /></button></div><button className="help-button" aria-label="Help" onClick={() => setHelp(true)}><CircleHelp size={19} /></button><span className="rail-version">v1.0</span></aside>
    <div className="workspace"><header className="topbar"><div className="brand-name">QNX<span>-Pulse</span><span className="brand-divider" /><nav className="breadcrumb" aria-label="Breadcrumb"><span>Workspace</span><ChevronRight size={11} /><span>Trace analysis</span><ChevronRight size={11} /><b>{mode === 'uploaded' ? filename : 'priority-inversion-lab'}</b></nav></div><div className="topbar-right"><span className={`connection ${report ? '' : 'pending'}`}><i className={report ? '' : 'offline'} />{report ? 'Analyzer connected' : 'Connecting'}</span><Tag>QNX 8.0</Tag><button className="icon-button" aria-label="Open quick guide" onClick={() => setHelp(true)}><BookOpen size={17} /></button></div></header>
      <main>
        <div className="page-heading"><div><div className="eyebrow"><span className="pulse-dot" />REAL-TIME, EXPLAINED</div><h1>Every microsecond tells a story.</h1><p>Turn scheduling traces and boot images into a clear path to a healthier system.</p></div><div className="heading-actions"><button className="button secondary" onClick={() => setUploadOpen(true)}><Upload size={15} />Import trace</button><button className="button primary" disabled={!report} onClick={() => report && download(report, 'qnx-pulse-report.json')}><ArrowDownToLine size={15} />Export report</button></div></div>
        <div className="session-bar"><div className="session-name"><span className="session-icon"><FileCode2 size={16} /></span><div><strong>{sessionName}</strong><small className="mono">{report ? `schema ${report.schema_version} · ${report.events.length} events · ${report.threads.length} threads` : 'waiting for analyzer'}</small></div><Tag color={mode === 'uploaded' ? 'purple' : 'amber'}>{report?.source.startsWith('synthetic') ? 'Synthetic fixture' : 'Imported capture'}</Tag></div><div className="session-controls"><Clock3 size={13} /><span className="mono">{time(report?.duration_us)} capture</span><span className="session-divider" /><div className="mode-switch" role="group" aria-label="Compare scenarios">{mode !== 'uploaded' && <><button className={mode === 'broken' ? 'active broken' : ''} disabled={busy} onClick={() => mode !== 'broken' && void loadDemo('broken')}><span />Inversion</button><button className={mode === 'fixed' ? 'active fixed' : ''} disabled={busy} onClick={() => mode !== 'fixed' && void loadDemo('fixed')}><span />Corrected</button></>}</div><label className="scenario-picker"><span>Scenario</span><select aria-label="Demo scenario" disabled={busy} value={mode} onChange={e => void loadDemo(e.target.value)}>{mode === 'uploaded' && <option value="uploaded">Imported trace</option>}<option value="broken">Inversion + boot hazards</option><option value="fixed">Corrected baseline</option></select><ChevronDown size={13} /></label><button className="icon-button" aria-label="Reload demo" disabled={busy} onClick={() => void loadDemo(mode === 'fixed' ? 'fixed' : 'broken')}><RefreshCw size={14} className={busy ? 'spin' : ''} /></button></div></div>
        {error && <div role="alert" className="error-banner"><TriangleAlert size={18} /><p>{error}</p><button aria-label="Dismiss error" onClick={() => setError('')}><X size={16} /></button></div>}
        {report && <>
          <MetricCards report={report} />
          <div className="tabs-bar" ref={timelineAnchor}><div role="tablist" aria-label="Diagnostic views"><button role="tab" aria-selected={tab === 'timeline'} className={tab === 'timeline' ? 'active' : ''} onClick={() => setTab('timeline')}><Waves size={15} />Scheduling timeline<span className="tab-count neutral">{report.findings.filter(f => f.start_us != null).length}</span></button><button role="tab" aria-selected={tab === 'boot'} className={tab === 'boot' ? 'active' : ''} onClick={() => setTab('boot')}><Layers3 size={15} />IFS boot inspector{report.boot?.findings.length ? <span className="tab-count">{report.boot.findings.length}</span> : null}</button><button role="tab" aria-selected={tab === 'recommendations'} className={tab === 'recommendations' ? 'active' : ''} onClick={() => setTab('recommendations')}><Sparkles size={15} />Fix recommendations</button></div><span className={`analysis-state ${errors ? '' : 'green-text'}`}>{errors ? <TriangleAlert size={13} /> : <CheckCircle2 size={13} />}{errors ? `${errors} errors · ${warnings} warnings` : 'No observed errors'}</span></div>
          {tab === 'timeline' && <><Timeline key={report.source + report.duration_us + mode} report={report} selected={selected} onSelect={setSelected} focusKey={focusKey} /><div className="diagnostics-grid"><Findings findings={report.findings} selected={selected} onSelect={setSelected} /><div className="right-stack"><FindingDetail finding={selected} report={report} onLocate={locate} onOpenBoot={() => setTab('boot')} /><CoreLoad report={report} /></div></div></>}
          {tab === 'boot' && <BootInspector key={mode} boot={report.boot} text={build} setText={setBuild} manifest={manifest} setManifest={setManifest} onUpdate={updateBoot} onError={setError} initialLine={selected?.kind.startsWith('boot') ? num(selected.evidence.line) : null} />}
          {tab === 'recommendations' && <Recommendations report={report} onError={setError} onJump={jump} />}
          {(report.warnings.length > 0 || report.boot?.warnings.length) ? <details className="coverage"><summary><CircleHelp size={14} /> Capture coverage &amp; limitations <span>{report.warnings.length + (report.boot?.warnings.length || 0)}</span></summary>{[...report.warnings, ...(report.boot?.warnings || [])].map((w, i) => <p key={i}>{w}</p>)}</details> : <div className="coverage-clean"><ShieldCheck size={14} />Synthetic fixtures include explicit ownership, priorities and job markers. Validate fixes with a measured QNX capture.</div>}
        </>}
        {!report && <div className="loading-panel panel">{busy ? <Loader2 size={30} className="spin" /> : <Terminal size={30} />}<h2>{busy ? 'Connecting to the analyzer…' : 'Start your local analyzer'}</h2><code>qnx-pulse serve --frontend frontend/dist</code><button className="button secondary" onClick={() => void loadDemo()}>Retry connection</button></div>}
        <footer><span><Activity size={13} /> QNX-Pulse <span className="muted"> / </span> Real-time clarity.</span><span>Built for QNX 8.0 <span className="muted">·</span> Host-based analysis <span className="muted">·</span> MIT licensed</span></footer>
      </main>
      <div className="status-bar" role="status"><span className={report ? 'ok' : 'warn'}><i />{report ? 'analyzer · local' : busy ? 'connecting…' : 'offline'}</span>{report && <><span className="sb-hide">{report.source}</span><span>{report.events.length} events</span><span className="sb-hide">{report.spans.length} spans</span><span className="sb-hide">{report.ipc.length} IPC</span><span className={errors ? 'err' : 'ok'}>{errors} errors · {warnings} warnings</span></>}<span className="sb-right sb-hide">{selected ? <><span className="sb-dot" style={{ background: selected.severity === 'error' ? palette.MUTEX : palette.SEND }} />{selected.id}</> : 'no selection'}</span></div>
    </div>
    {uploadOpen && <div className="modal-backdrop" onClick={() => setUploadOpen(false)}><section className="modal panel" role="dialog" aria-modal="true" aria-labelledby="import-title" onClick={e => e.stopPropagation()}><div className="panel-heading"><h2 id="import-title"><Upload size={18} /> Import a trace</h2><button className="icon-button" aria-label="Close import dialog" onClick={() => setUploadOpen(false)}><X size={18} /></button></div><div className="modal-content"><label className="drop-zone"><FolderOpen size={32} /><strong>{filename || 'Choose JSON, JSONL, CSV or traceprinter text'}</strong><span>Local analysis · 16 MiB maximum · never executed</span><input autoFocus type="file" accept=".json,.jsonl,.csv,.txt,.trace,.kev" onChange={e => void upload(e.target.files?.[0])} /></label><label>Format<select value={traceFormat} onChange={e => setTraceFormat(e.target.value)}><option value="auto">Auto-detect</option>{['json', 'jsonl', 'csv', 'traceprinter'].map(f => <option key={f}>{f}</option>)}</select></label><label>Cycles per second <span className="muted">(traceprinter header override, optional)</span><input type="number" min="1" value={cycles} onChange={e => setCycles(e.target.value)} placeholder="Read from TRACE_CYCLES_PER_SEC" /></label><p className="privacy"><LockKeyhole size={14} />For binary captures, run <code>qnx-pulse import-kev capture.kev -o trace.json</code> with the QNX SDP, then import the JSON.</p><button className="button primary" disabled={busy || !traceText} onClick={() => void analyzeUpload()}>{busy ? <Loader2 size={15} className="spin" /> : <Play size={15} />}Analyze capture</button></div></section></div>}
    {help && <div className="modal-backdrop" onClick={() => setHelp(false)}><section className="modal panel" role="dialog" aria-modal="true" aria-label="Quick guide" onClick={e => e.stopPropagation()}><div className="panel-heading"><h2><BookOpen size={18} /> Your first diagnostic</h2><button className="icon-button" aria-label="Close quick guide" onClick={() => setHelp(false)}><X size={18} /></button></div><div className="modal-content guide"><p><b>01</b> Explore the labelled inversion fixture. Click a shaded span to follow the three-thread wait chain.</p><p><b>02</b> Switch to “Corrected baseline” to compare restored priority inheritance and boot synchronization.</p><p><b>03</b> Import your own trace. Use the IFS tab to load a buildfile and declare its dependency manifest.</p><p><b>04</b> Export a report and gate CI with <code>qnx-pulse check trace.json --require-job-markers</code>.</p><div className="shortcut-grid"><span><kbd>Drag</kbd> pan timeline</span><span><kbd>Ctrl</kbd>+<kbd>Wheel</kbd> zoom at cursor</span><span><kbd>Shift</kbd>+<kbd>Drag</kbd> zoom to range</span><span><kbd>[</kbd> <kbd>]</kbd> step inversions</span><span><kbd>F</kbd> focus selection</span><span><kbd>0</kbd> fit capture</span></div><p>Jitter is absolute deviation from each thread's median response. A consistently late task can have zero jitter. Read deadline misses alongside percentiles.</p><p className="green-text">Full walkthrough: CODELAB.md in this workspace.</p></div></section></div>}
  </div>
}
