export type KernelEvent = {
  ts_us: number; event: string; pid: number; tid: number; cpu: number | null;
  priority: number | null; name: string | null; target_pid: number | null;
  target_tid: number | null; job_id: string | null; deadline_us: number | null;
}
export type Finding = {
  id: string; kind: string; severity: 'error' | 'warning' | 'info'; title: string; detail: string;
  start_us: number | null; end_us: number | null; threads: string[];
  evidence: Record<string, unknown>; recommendation: string;
}
export type Span = { thread: string; state: string; cpu: number | null; priority: number | null; start_us: number; end_us: number }
export type Thread = { id: string; name: string; base_priority: number | null; priority: number | null; cpu: number | null }
export type Transaction = { sender: string; receiver: string | null; resource: string; start_us: number; end_us: number; latency_us: number; incomplete: boolean; received_us?: number | null; message_id?: string | null }
export type Boot = {
  entries: { path: string; source: string; type: string; optional: boolean; line: number }[];
  commands: { executable: string; command: string; line: number; background: boolean }[];
  waits: { resource: string; line: number; timeout: string; provider_lines: number[] }[];
  dependency_edges: { consumer: string; resource: string; line: number; providers: number[] }[];
  findings: Finding[]; warnings: string[];
  coverage: { manifest_entries: number; script_commands: number; verified_binaries: string[] };
}
export type Report = {
  schema_version: string; source: string; start_us: number; duration_us: number; events: KernelEvent[]; threads: Thread[];
  spans: Span[]; ipc: Transaction[]; findings: Finding[]; warnings: string[]; boot: Boot | null;
  metrics: {
    cpu_utilization: number[]; cpu_imbalance: number; cpu_state_coverage: boolean; deadline_misses: number; inversion_count: number;
    job_count: number; completed_jobs: number; max_ipc_us: number | null;
    jitter: Quantiles; response: Quantiles; lateness: Quantiles;
    ipc: { resource: string; count: number; incomplete: number; max_us: number | null; p50_us: number | null; p95_us: number | null; p99_us: number | null }[];
  }
}
export type Quantiles = { p50_us: number | null; p95_us: number | null; p99_us: number | null }
export type Demo = { report: Report; build_text: string; manifest: Record<string, unknown>; trace: unknown }
export type Recommendation = { mode: string; ai_text: string | null; warning: string | null; rules: { kind: string; action: string; severity: string; finding_ids: string[] }[] }
