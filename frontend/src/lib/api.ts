// src/lib/api.ts
import { supabase } from "@/integrations/supabase/client";

export const API_BASE_URL: string =
  import.meta.env.VITE_API_BASE_URL ?? "/api";

export type RoundType = "exam" | "technical_interview" | "hr_interview";

export const ROUND_TYPE_LABELS: Record<RoundType, string> = {
  exam: "Online Exam",
  technical_interview: "Technical Interview",
  hr_interview: "HR Interview",
};

export interface TrainingModule {
  title: string;
  skill: string;
  duration_days: number;
  type: "course" | "project" | "mentor_session";
  category: "onboarding" | "gap";
}

export interface TrainingPlan {
  plan_id: number;
  candidate_id: number;
  candidate_name: string;
  job_title: string;
  path: "personalised" | "general";
  skill_gaps: { skill: string; priority: "high" | "medium" | "low"; reason: string }[];
  modules: TrainingModule[];
  total_duration_days: number;
  summary: string | null;
  status: "pending_approval" | "approved" | "in_progress" | "completed";
  approved_by: string | null;
  approved_at: string | null;
}

export interface JoiningDetails {
  onboarding_location: string | null;
  reporting_time: string | null;
  contact_name: string | null;
  contact_email: string | null;
  contact_phone: string | null;
}

export const EMPTY_JOINING_DETAILS: JoiningDetails = {
  onboarding_location: null,
  reporting_time: null,
  contact_name: null,
  contact_email: null,
  contact_phone: null,
};

export type DocType = "id_proof" | "address_proof" | "education_certificate" | "pan_card";

export const DOC_TYPE_LABELS: Record<DocType, string> = {
  id_proof: "ID proof",
  address_proof: "Address proof",
  education_certificate: "Education certificate",
  pan_card: "PAN card",
};

export const DOC_TYPES = Object.keys(DOC_TYPE_LABELS) as DocType[];

export interface OnboardingDocument {
  document_id: number;
  doc_type: DocType;
  filename: string;
  status: "uploaded" | "approved" | "rejected";
  reject_reason: string | null;
  uploaded_at: string | null;
}

export interface OnboardingTraining {
  plan_id: number;
  status: TrainingPlan["status"];
  total: number;
  done: number;
  completed_modules: number[];
  modules: (TrainingModule & { done: boolean })[];
}

export type OnboardingStatus =
  | "offer_sent"
  | "offer_accepted"
  | "offer_declined"
  | "documents_verified"
  | "joined"
  | "completed";

export const ONBOARDING_STATUS_LABELS: Record<OnboardingStatus, string> = {
  offer_sent: "Offer sent",
  offer_accepted: "Offer accepted",
  offer_declined: "Offer declined",
  documents_verified: "Documents verified",
  joined: "Joined",
  completed: "Completed",
};

export interface Onboarding {
  onboarding_id: number;
  candidate_id: number;
  candidate_name: string;
  candidate_email: string;
  job_id: number;
  job_title: string;
  status: OnboardingStatus;
  joining_date: string | null;
  decline_reason: string | null;
  phone: string | null;
  address: string | null;
  emergency_name: string | null;
  emergency_phone: string | null;
  offer_sent_at: string | null;
  responded_at: string | null;
  joined_at: string | null;
  completed_at: string | null;
  joining_details: JoiningDetails;
  documents: OnboardingDocument[];
  training: OnboardingTraining | null;
}

export type OnboardingDetails = Pick<Onboarding, "phone" | "address" | "emergency_name" | "emergency_phone">;

export type ScreeningStatus = "shortlisted" | "on_hold" | "rejected";

export interface GithubBreakdown {
  username?: string;
  note?: string;
  jd_relevance?: number;
  recent_activity?: number;
  project_quality?: number;
  popularity?: number;
  profile?: number;
  top_repos?: string[];
}

export interface ScreenedCandidate {
  candidate_id: number;
  job_id: number;
  name: string;
  email: string;
  fit_score: number | null;
  pipeline_status: string | null;
  resume_score: number | null;
  github_username: string | null;
  github_score: number | null;
  github_breakdown: GithubBreakdown | null;
  final_score: number | null;
  screening_status: ScreeningStatus | null;
  screening_reason: string | null;
  missing_skills: string[] | null;
  status_overridden_by: string | null;
  status_overridden_at: string | null;
}

// fetch() that sends the Supabase login token, so the backend knows who is calling.
export async function authFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const { data } = await supabase.auth.getSession();
  const headers = new Headers(init.headers);
  const token = data.session?.access_token;
  if (token) headers.set("Authorization", `Bearer ${token}`);
  return fetch(input, { ...init, headers });
}

// Throws an Error carrying the server's `detail` message on non-2xx responses.
async function jsonOrThrow(response: Response) {
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* keep default message */
    }
    throw new Error(detail);
  }
  return response.json();
}

export const api = {
  // === HR Endpoints ===

  getPendingInterviews: async () => {
    const response = await authFetch(`${API_BASE_URL}/pending-interviews`);
    if (!response.ok) throw new Error("Failed to fetch pending interviews");
    return response.json();
  },

  getAllCandidates: async (jobId: string) => {
    const response = await authFetch(`${API_BASE_URL}/jobs/${jobId}/candidates`);
    if (!response.ok) throw new Error("Failed to fetch candidates");
    return response.json();
  },

  approveInterview: async (interviewId: string) => {
    const response = await authFetch(
      `${API_BASE_URL}/pending-interviews/${interviewId}/approve`,
      { method: "POST" }
    );
    if (!response.ok) throw new Error("Failed to approve interview");
    return response.json();
  },

  getJobs: async () => {
    const response = await authFetch(`${API_BASE_URL}/jobs`);
    if (!response.ok) throw new Error("Failed to fetch jobs");
    return response.json();
  },

  createJob: async (
    title: string,
    description: string,
    rounds?: { round_type: RoundType; name?: string; pass_percent?: number }[],
    joining?: Partial<JoiningDetails>
  ) =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/jobs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title,
          description_text: description,
          ...(rounds ? { rounds } : {}),
          ...(joining ?? {}),
        }),
      })
    ),

  getJoiningDetails: async (jobId: number): Promise<JoiningDetails> =>
    jsonOrThrow(await authFetch(`${API_BASE_URL}/jobs/${jobId}/joining-details`)),

  setJoiningDetails: async (jobId: number, details: JoiningDetails): Promise<JoiningDetails> =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/jobs/${jobId}/joining-details`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(details),
      })
    ),

  // HR override of the automatic shortlisting decision
  overrideScreening: async (candidateId: number, status: ScreeningStatus): Promise<ScreenedCandidate> =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/candidates/${candidateId}/screening-status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      })
    ),

  getJobShortlist: async (jobId: string) => {
    const response = await authFetch(`${API_BASE_URL}/jobs/${jobId}/shortlist`);
    if (!response.ok) throw new Error("Failed to fetch shortlist");
    return response.json();
  },

  submitFeedback: async (
    jobId: string,
    candidateId: string,
    decision: string,
    comments: string
  ) => {
    const response = await authFetch(
      `${API_BASE_URL}/jobs/${jobId}/candidates/${candidateId}/feedback`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          hr_decision: decision,
          hr_comments: comments,
        }),
      }
    );
    if (!response.ok) throw new Error("Failed to submit feedback");
    return response.json();
  },

  // === NEW: Detailed Score (Grand Project) ===
  getDetailedAnalysis: async (candidateId: string) => {
    const response = await authFetch(
      `${API_BASE_URL}/candidates/${candidateId}/analysis`
    );
    if (!response.ok) throw new Error("Failed to fetch detailed analysis");
    return response.json();
  },

  // === NEW: Chat with SQL (Grand Project) ===
  getChatResponse: async (question: string, chatHistory: any[]) => {
    const response = await authFetch(`${API_BASE_URL}/hr/chat-analytics`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: question,
        chat_history: chatHistory,
      }),
    });
    if (!response.ok) throw new Error("Failed to get chat response");
    return response.json();
  },

  // === NEW: Get Candidate Exam Results (Grand Project) ===
  getCandidateExamResults: async (candidateId: string) => {
    const response = await authFetch(
      `${API_BASE_URL}/hr/candidate-exams/${candidateId}`
    );
    if (!response.ok) throw new Error("Failed to fetch exam results");
    return response.json();
  },

  // === Hiring rounds ===

  getPendingRoundStarts: async () => (await jsonOrThrow(await authFetch(`${API_BASE_URL}/pending-round-starts`))),

  startRound: async (candidateRoundId: number) =>
    jsonOrThrow(await authFetch(`${API_BASE_URL}/candidate-rounds/${candidateRoundId}/start`, { method: "POST" })),

  getRoundDecisions: async () => jsonOrThrow(await authFetch(`${API_BASE_URL}/round-decisions`)),

  decideRound: async (candidateRoundId: number, decision: "pass" | "fail", notes?: string) =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/candidate-rounds/${candidateRoundId}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decision, notes }),
      })
    ),

  // Interview rounds: HR enters a 0-100 score; the round's pass % decides.
  scoreRound: async (candidateRoundId: number, score: number, notes?: string) =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/candidate-rounds/${candidateRoundId}/score`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ score, notes }),
      })
    ),

  // Exam rounds whose AI scoring failed: try again.
  rescoreRound: async (candidateRoundId: number) =>
    jsonOrThrow(await authFetch(`${API_BASE_URL}/candidate-rounds/${candidateRoundId}/rescore`, { method: "POST" })),

  getFinalApprovals: async () => jsonOrThrow(await authFetch(`${API_BASE_URL}/final-approvals`)),

  finalDecision: async (candidateId: number, decision: "select" | "reject", notes?: string) =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/candidates/${candidateId}/final-decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decision, notes }),
      })
    ),

  // === Training plans ===

  getTrainingPlans: async () => jsonOrThrow(await authFetch(`${API_BASE_URL}/training-plans`)),

  seedTrainingDemo: async () =>
    jsonOrThrow(await authFetch(`${API_BASE_URL}/training-plans/seed-demo`, { method: "POST" })),

  updateTrainingPlan: async (planId: number, modules: TrainingModule[]) =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/training-plans/${planId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ modules }),
      })
    ),

  switchTrainingToGeneral: async (planId: number) =>
    jsonOrThrow(await authFetch(`${API_BASE_URL}/training-plans/${planId}/switch-general`, { method: "POST" })),

  approveTrainingPlan: async (planId: number, approvedBy?: string) =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/training-plans/${planId}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approved_by: approvedBy }),
      })
    ),

  progressTrainingPlan: async (planId: number) =>
    jsonOrThrow(await authFetch(`${API_BASE_URL}/training-plans/${planId}/progress`, { method: "POST" })),

  // === Onboarding (HR) ===

  getOnboardings: async (): Promise<Onboarding[]> => jsonOrThrow(await authFetch(`${API_BASE_URL}/onboardings`)),

  getOnboarding: async (onboardingId: number): Promise<Onboarding> =>
    jsonOrThrow(await authFetch(`${API_BASE_URL}/onboardings/${onboardingId}`)),

  approveDocument: async (onboardingId: number, docType: DocType): Promise<Onboarding> =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/onboardings/${onboardingId}/documents/${docType}/approve`, { method: "POST" })
    ),

  rejectDocument: async (onboardingId: number, docType: DocType, reason: string): Promise<Onboarding> =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/onboardings/${onboardingId}/documents/${docType}/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason }),
      })
    ),

  // The file comes through the API with the login token, so it is returned as a Blob.
  downloadDocument: async (onboardingId: number, docType: DocType): Promise<Blob> => {
    const response = await authFetch(`${API_BASE_URL}/onboardings/${onboardingId}/documents/${docType}`);
    if (!response.ok) await jsonOrThrow(response);
    return response.blob();
  },

  runAutomation: async (): Promise<Record<string, number>> =>
    jsonOrThrow(await authFetch(`${API_BASE_URL}/automation/run`, { method: "POST" })),

  // === Onboarding (new hire) ===

  getMyOnboarding: async (): Promise<Onboarding[]> => jsonOrThrow(await authFetch(`${API_BASE_URL}/my-onboarding`)),

  acceptOffer: async (onboardingId: number, joiningDate: string): Promise<Onboarding> =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/onboardings/${onboardingId}/accept`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ joining_date: joiningDate }),
      })
    ),

  declineOffer: async (onboardingId: number, reason?: string): Promise<Onboarding> =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/onboardings/${onboardingId}/decline`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: reason || null }),
      })
    ),

  updateOnboardingDetails: async (onboardingId: number, details: OnboardingDetails): Promise<Onboarding> =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/onboardings/${onboardingId}/details`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(details),
      })
    ),

  uploadDocument: async (onboardingId: number, docType: DocType, file: File): Promise<Onboarding> => {
    const form = new FormData();
    form.append("doc_type", docType);
    form.append("file", file);
    return jsonOrThrow(
      await authFetch(`${API_BASE_URL}/onboardings/${onboardingId}/documents`, { method: "POST", body: form })
    );
  },

  toggleTrainingModule: async (onboardingId: number, index: number): Promise<Onboarding> =>
    jsonOrThrow(
      await authFetch(`${API_BASE_URL}/onboardings/${onboardingId}/training/${index}/toggle`, { method: "POST" })
    ),

  // === Candidate & Public Endpoints ===

  uploadCandidate: async (
    jobId: string,
    name: string,
    email: string,
    resume: File
  ) => {
    const formData = new FormData();
    formData.append("name", name);
    formData.append("email", email);
    formData.append("resume", resume);

    const response = await authFetch(`${API_BASE_URL}/jobs/${jobId}/candidates`, {
      method: "POST",
      body: formData,
    });
    if (!response.ok) throw new Error("Failed to upload candidate");
    return response.json();
  },

  getCandidateStatus: async (email: string) => {
    // This endpoint still needs to be built on the backend
    const response = await authFetch(
      `${API_BASE_URL}/candidate-status?email=${encodeURIComponent(email)}`
    );
    if (!response.ok) throw new Error("Failed to fetch candidate status");
    return response.json();
  },

  // === NEW: Exam Platform (Grand Project) ===
  getExamQuestions: async (token: string) => {
    const response = await authFetch(`${API_BASE_URL}/exam/${token}`);
    if (!response.ok) throw new Error("Failed to fetch exam. Link may be invalid or expired.");
    return response.json();
  },

  submitExamAnswers: async (token: string, answers: any) => {
    const response = await authFetch(`${API_BASE_URL}/exam/${token}/submit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers: answers }),
    });
    if (!response.ok) throw new Error("Failed to submit exam");
    return response.json();
  },

  // === NEW: Analytics Dashboard ===
  getDashboardMetrics: async () => {
    const response = await authFetch(`${API_BASE_URL}/analytics/dashboard`);
    if (!response.ok) throw new Error("Failed to fetch dashboard metrics");
    return response.json();
  },
};