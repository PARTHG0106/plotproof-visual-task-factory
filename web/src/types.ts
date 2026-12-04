export type Variant = 'base' | 'evidence' | 'style';
export interface Check { name: string; passed: boolean; detail?: unknown }
export interface Validation { accepted?: boolean; checks?: Check[]; limitations?: unknown }
export interface Task {
  id: string; group_id: string; seed: number; split: string; variant: Variant; family: string; operation: string; difficulty: string;
  question: string; answer: string | number; answer_type: string; program?: Record<string, unknown>;
  chart: { categories: string[]; series: string[]; values: number[][]; title: string; unit: string };
  validation?: Validation; intervention?: unknown; image_url?: string; image_path?: string; image_sha256?: string; task_sha256?: string;
}
export interface Manifest { id: string; created_at?: string; seed?: number; group_count: number; task_count: number; rejected_groups?: number; coverage?: unknown; generator_version?: string; content_sha256?: string }
export interface Run { id: string; suite_id: string; suite_fingerprint?: string; prompt_version?: string; evaluator_source_sha256?: string; provider: string; model: string; status: string; created_at?: string; completed_at?: string; config?: Record<string, unknown>; selection?: { task_ids?: string[]; task_count?: number; group_count?: number }; request_count?: number; runtime_seconds?: number; error?: unknown }
export interface Response { task_id: string; group_id: string; variant: Variant; family: string; operation: string; difficulty: string; expected_answer: string | number; raw_response?: string; parsed_answer?: string | number | null; correct: boolean; status: string; latency_ms?: number; usage?: unknown; error?: unknown }
export interface Overview { suites: Manifest[]; runs: Run[]; totals: { suites: number; tasks: number; groups: number; runs: number }; capabilities: { families: string[]; operations: string[]; difficulties: string[] }; compute?: Record<string, unknown> }
export interface RunDetail { run: Run; metrics: Record<string, unknown> | null; responses: Response[] }
export interface SuiteDetail { manifest: Manifest; tasks: Task[] }
