/** Types that mirror the FastAPI response models (backend/app/models). */

export const JOB_STATUSES = [
  'new',
  'fetching',
  'needs_jd',
  'analyzing',
  'needs_input',
  'tailoring',
  'contacts',
  'review',
  'done',
  'skipped',
  'error',
] as const
export type JobStatus = (typeof JOB_STATUSES)[number]

export type Language = 'en' | 'de'
export type JobSource = 'link' | 'text' | 'gmail' | 'watchlist' | 'arbeitsagentur'
export type RerunStep = 'gap_analysis' | 'tailor' | 'contacts'

export interface Job {
  id: number
  url: string | null
  jd_text: string | null
  company: string | null
  role: string | null
  location: string | null
  language: Language | null
  cover_letter_required: boolean | null
  match_score: number | null
  jd_extract: JdExtract | null
  gap_report: GapReport | null
  tailor_report: TailorReport | null
  cover_letter: string | null
  contacts_report: ContactsReport | null
  listing?: Listing | null
  fit?: Fit | null
  /** Your own priority, 1 to 10. */
  priority?: number | null
  source: JobSource
  status: JobStatus
  error_message: string | null
  output_dir: string | null
  created_at: string
  updated_at: string
}

/** What the alert email or search listed before the job page was read. */
export interface Listing {
  provider?: 'stepstone' | 'xing' | 'indeed' | 'arbeitsagentur'
  details?: string[]
  snippet?: string | null
  title_cut?: boolean
  page?: { read: boolean; method?: string | null; reason?: string }
  dates?: JobDates
}

/** Dates from the job page, the search or the JD: ISO days, start as written. */
export interface JobDates {
  posted?: string | null
  apply_by?: string | null
  start?: string | null
}

export type JobType =
  'werkstudent' | 'internship' | 'thesis' | 'part_time' | 'full_time' | 'apprenticeship' | 'unknown'

/** The filter's decision: from the job-type and seniority rules, or Claude's fit score. */
export interface Fit {
  verdict: 'in' | 'out'
  by: 'rules' | 'claude'
  score: number | null
  job_type: JobType
  reason: string
  at: string
}

export interface FilterSettings {
  job_types: string[]
  looking_for: string
  min_fit: number
  auto_skip: boolean
}

export interface FilterConfig {
  filter: FilterSettings
  ai: string[]
  software: string[]
  entry_level: string[]
  exclude: string[]
  locations: { countries: string[]; cities: string[]; remote_ok: boolean }
  ba_enabled: boolean
  ba_queries: string[]
  ba_locations: string[]
}

export interface FilterState {
  config: FilterConfig
  job_types: Record<string, string>
  running: boolean
  pending: number
  kept: number
  filtered_out: number
  last_run_at: string | null
  last_kept: number | null
  last_filtered: number | null
  last_unscored: number | null
  last_paused: string | null
}

export interface BaSearchState {
  enabled: boolean
  running: boolean
  queries: string[]
  locations: string[]
  radius_km: number
  days: number
  last_run_at: string | null
  last_found: number | null
  last_matched: number | null
  last_new_job_ids: number[]
  last_error: string | null
}

export interface JdExtract {
  company: string
  role: string
  location: string | null
  language: Language
  cover_letter_required: boolean
  required_skills: string[]
  preferred_skills: string[]
  dates?: JobDates
}

export type SkillStatus = 'matched' | 'partial' | 'missing'

export interface SkillVerdict {
  skill: string
  kind: 'required' | 'preferred'
  status: SkillStatus
  evidence: string[]
  note: string | null
}

export interface GapReport {
  summary: string
  skills: SkillVerdict[]
  /** The projects for the CV's slots, best match first. */
  projects?: { project_id: string; reason: string }[]
  /** Reports from before project slots: the slot 1 pick only. */
  slot1?: { project_id: string | null; reason: string }
  cvrole: string | null
  suggested_edits: { target: string; change: string; evidence: string[] }[]
  questions: { question: string; why: string; skill: string | null }[]
  match_score: number
  warnings: string[]
}

export interface DiffChunk {
  op: 'equal' | 'insert' | 'delete'
  text: string
}

export interface TailorReport {
  language: Language
  tex_path: string
  pdf_path: string | null
  pages: number | null
  passed: boolean
  problems: string[]
  warnings: string[]
  attempts: { number: number; problems: string[]; pages: number | null }[]
  cvrole: string | null
  fact_check: {
    location: string
    text: string
    evidence: string[]
    ok: boolean
    problems: string[]
  }[]
  diff: { location: string; words_added: number; words_removed: number; chunks: DiffChunk[] }[]
  /** Set once you saved the CV in the editor. */
  edited?: { version: number; source: string; at: string }
}

export interface ContactsReport {
  domain: string | null
  domain_source_url: string | null
  hunter: { status: string; message?: string; kept?: number; searches_left?: number | null }
  people_found: number
}

export interface JobEvent {
  id: number
  job_id: number
  from_status: JobStatus | null
  to_status: JobStatus
  step: string | null
  message: string | null
  created_at: string
}

export interface Answer {
  id: number
  job_id: number
  question: string
  why: string | null
  skill: string | null
  answer: string | null
  created_at: string
  answered_at: string | null
}

export interface Contact {
  id: number
  job_id: number
  kind: 'hr_email' | 'linkedin'
  name: string | null
  title: string | null
  email: string | null
  linkedin_url: string | null
  reason: string | null
  source_url: string | null
  verified: boolean
  created_at: string
}

export interface Draft {
  id: number
  job_id: number
  contact_id: number | null
  kind: 'email' | 'linkedin_note'
  recipient: string | null
  subject: string | null
  body: string
  status: 'text' | 'pending' | 'created' | 'failed'
  status_message: string | null
  gmail_draft_id: string | null
  created_at: string
  updated_at: string
}

export type AtsKind =
  'greenhouse' | 'lever' | 'personio' | 'smartrecruiters' | 'ashby' | 'workday' | 'html'

export type CheckStatus = 'ok' | 'error' | 'needs_url' | 'manual'

export interface WatchlistCompany {
  id: number
  company: string
  careers_url: string | null
  careers_source_url: string | null
  ats: AtsKind
  active: boolean
  locations: string | null
  last_checked_at: string | null
  last_status: CheckStatus | null
  last_error: string | null
  last_found: number | null
  last_matched?: number | null
  last_new_job_ids: number[]
  created_at: string
}

export interface WatchlistRun {
  started: boolean
  running: boolean
  /** Why nothing started, e.g. "Already checked today." */
  skipped?: string | null
}

export interface CheckNowResult {
  watchlist: WatchlistRun
  alerts_started: boolean
  alerts_error: string | null
}

export interface CompanyCheck {
  status: CheckStatus | null
  found: number
  matched: number
  created: number[]
  error: string | null
  company: WatchlistCompany
}

export interface RunStarted {
  job_id: number
  status: JobStatus
  message: string
}

// ---------- CV editor ----------

export interface FieldDiff {
  location: string
  words_added: number
  words_removed: number
  chunks: DiffChunk[]
}

export interface CvProject {
  kind: string // 'project' or 'placeholder'
  name: string
  tech: string
  bullets: string[]
  removed: boolean
}

export interface CvExperience {
  role: string
  org: string
  dates: string
  location: string
  tech: string
  bullets: string[]
}

export interface CvSkill {
  label: string
  items: string
  locked: boolean
}

/** The editable CV, in plain text: **term** marks a highlight. */
export interface CvContent {
  role: string
  projects: CvProject[]
  experiences: CvExperience[]
  skills: CvSkill[]
}

export interface CvIssue {
  rule: string
  message: string
  severity: 'error' | 'warning'
}

export interface CvFieldCheck {
  words: number | null
  verb: string | null
  issues: CvIssue[]
}

export interface CvCheckReport {
  fields: Record<string, CvFieldCheck>
  projects: { index: number; kind: string; words: number; low: number; high: number }[]
  problems: string[]
  warnings: string[]
  errors: number
}

export type CvSource = 'agent' | 'manual' | 'rewrite' | 'chat' | 'restore'

export interface CvVersion {
  number: number
  source: CvSource
  note: string | null
  pages: number | null
  passed: boolean
  problems: string[]
  created_at: string
}

export interface CvState {
  content: CvContent
  language: Language
  version: CvVersion
  checks: CvCheckReport
  pdf: string | null
  pages: number | null
  passed: boolean
}

export interface CvRewriteOption {
  text: string
  evidence: string[]
  note: string
  check: CvFieldCheck
}

export interface CvChatEdit {
  field: string
  text: string
  evidence: string[]
  why: string
  status: 'proposed' | 'applied' | 'dismissed'
}

export interface CvChatMessage {
  id: number
  role: 'user' | 'assistant'
  text: string
  edits: CvChatEdit[]
  created_at: string
}

// ---------- Knowledge page (cv/facts.yaml) ----------

export interface FactEntry {
  id: string
  tools: string[]
  /** Points (one per line) or paragraphs; numbers and tools here count as facts. */
  description?: string | null
}

export interface FactExperience extends FactEntry {
  role: string
  org: string
  dates: string
  location: string
}

export interface FactProject extends FactEntry {
  name: string
  source_file?: string | null
}

export interface FactNote {
  id: string
  title: string
  text: string
}

export interface FactAchievement {
  name: string
  date: string
  detail: string
  url?: string | null
  doi?: string | null
}

export interface FactPerson {
  name: string
  location: string
  languages: Record<string, string>
  links?: Record<string, string>
}

export interface FactEducation {
  institution: string
  degree: string
  dates: string
  grade?: string | null
}

export interface Facts {
  confirmed: boolean
  updated: string
  person: FactPerson
  education: FactEducation[]
  skills: Record<string, string[]>
  experience: FactExperience[]
  projects: FactProject[]
  certifications?: FactAchievement[]
  publications?: FactAchievement[]
  hackathons?: FactAchievement[]
  notes?: FactNote[]
}

export interface FactsState {
  facts: Facts
  /** Skill categories that are lines on the CV: they keep their names. */
  cv_skill_labels: string[]
  uncovered: string[]
}

export type OrganizeKind = 'experience' | 'project' | 'note'

export interface Organized {
  points: string[]
  tools: string[]
}
