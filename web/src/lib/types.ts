// Mirrors the SSE payloads emitted by api/runner._publish on the backend.
// Each payload also carries `seq`, the job-global monotonic id that goes out
// as the SSE `id:` line. The UI reads it from MessageEvent.lastEventId (see
// lib/sse.ts), not from the parsed body, so it is not modelled here.

export type JobStatus =
  | "pending"
  | "running"
  | "done"
  | "error"
  | "cancelled"
  | "interrupted";

export interface ReportTask {
  code: string;
  year: number;
  report_type: string;
  status: "pending" | "running" | "done" | "error" | "skipped";
  stage: string;
  error?: string;
}

export interface TaskProgress {
  done: number;
  total: number;
  succeeded: number;
  failed: number;
  items: ReportTask[];
}

export interface ArtifactState {
  artifact_status?: "none" | "pending" | "stored" | "failed" | "missing";
  artifact_error?: string | null;
  artifact_durable?: boolean;
}

export type JobEvent = (
  | { type: "status"; status: string }
  | { type: "task_progress"; progress: TaskProgress }
  | {
      type: "log";
      level: string;
      message: string;
      module: string;
      ts: string;
    }
  | { type: "done"; rows: number; result_path: string | null }
  | { type: "error"; error: string; trace: string }
  | { type: "eof" }) & ArtifactState & { history_saved?: boolean; history_syncing?: boolean };

export interface CreateJobRequest {
  company_codes: string[];
  years: number[];
  report_types: string[];
  financial_data_csv?: string | null;
  financial_data_source?: "none" | "akshare";
}

export interface CreateJobResponse {
  job_id: string;
  status: JobStatus;
}

export interface JobSnapshot extends ArtifactState {
  id: string;
  status: JobStatus;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  result_path: string | null;
  history_length: number;
  created_at?: string;
  updated_at?: string;
  progress?: TaskProgress;
  rows?: number;
  download_available?: boolean;
  history_saved?: boolean;
  history_syncing?: boolean;
  deletion_pending?: boolean;
  can_rerun?: boolean;
  rerun_unavailable_reason?: string | null;
  spec: {
    company_codes: string[];
    company_names?: Record<string, string>;
    years: number[];
    report_types: string[];
    financial_data_source?: "none" | "akshare";
    financial_data_csv?: string | null;
    rerun_safe?: boolean;
  };
}

export interface JobSummary extends JobSnapshot {
  created_at: string;
  updated_at: string;
  progress: TaskProgress;
  rows: number;
  download_available: boolean;
}
