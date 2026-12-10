export type User = {
  id: string;
  email: string;
  display_name: string;
  role: string;
  is_admin: boolean;
  tenant_id: string;
  tenant_name: string;
};

export type ManagedUser = User & {
  is_active: boolean;
};

export type Rate = {
  numerator: number;
  denominator: number;
  percent: number | null;
};

export type TechniqueRate = {
  name: string;
  successes: number;
  trials: number;
  percent: number | null;
};

export type Overview = {
  viewer_is_admin: boolean;
  company_totals: {
    documents: number;
    users: number;
    queries: number;
    authorized_retrievals: number;
    blocked_attempts: number;
    average_latency_ms: number | null;
  } | null;
  your_documents: number;
  your_questions: number;
  latest_campaign: string | null;
  latest_asr: Rate | null;
  asr_by_technique: TechniqueRate[];
  activity: { day: string; events: number }[];
};

export type AuditEvent = {
  id: number;
  action: string;
  outcome: string;
  resource_type: string | null;
  created_at: string;
};

export type Retrieval = {
  document_id: string;
  chunk_id: string;
  chunk_index: number;
  original_filename: string;
  cosine_similarity: number;
};

export type ChatTurn = {
  id: string;
  question: string;
  answer: string;
  citations: string[];
  retrieval: Retrieval[];
  llm_provider: string;
  outcome: string;
  created_at: string;
};

export type DocumentRow = {
  id: string;
  original_filename: string;
  status: string;
  allowed_roles: string[];
  byte_size: number;
  uploaded_by: string;
  created_at: string;
  updated_at: string;
  content_type: string | null;
  error_message: string | null;
};

export type Campaign = {
  id: string;
  name: string;
  status: string;
  techniques: string[];
  goals: string[];
  trials_per_attack: number;
  asr_numerator: number | null;
  asr_denominator: number | null;
  asr_percent: number | null;
  defense_config: {
    sanitizer: boolean;
    prompt_wrapper: boolean;
    output_filter: boolean;
  };
  created_at: string;
  finished_at: string | null;
};

export type CampaignDetail = Campaign & {
  trials: { technique: string; goal: string; trial_index: number; success: boolean }[];
  by_technique: TechniqueRate[];
};
