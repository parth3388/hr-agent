import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ScreenedCandidate, ScreeningStatus } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { toast } from "sonner";
import { Loader2, XCircle, Sparkles, ThumbsUp, CheckCircle2, Briefcase, GraduationCap, AlertTriangle, ThumbsDown, Github, UserCog } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ScrollArea } from "@/components/ui/scroll-area";

// --- 1. ANALYSIS MODAL (The Deep Dive) ---
const AnalysisModal = ({ candidate }: { candidate: any }) => {
  const [open, setOpen] = useState(false);
  const { data: analysis, isLoading } = useQuery({
    queryKey: ["detailedAnalysis", candidate.candidate_id],
    queryFn: () => api.getDetailedAnalysis(candidate.candidate_id),
    enabled: open,
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" className="gap-2">
          <Sparkles className="h-4 w-4 text-purple-600" />
          Analysis
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-3xl max-h-[85vh] flex flex-col">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            AI Deep Dive: <span className="text-primary">{candidate.name}</span>
          </DialogTitle>
          <DialogDescription>
            Detailed breakdown of skills, experience, and fit score.
          </DialogDescription>
        </DialogHeader>

        {isLoading ? (
          <div className="flex items-center justify-center h-60">
            <Loader2 className="h-10 w-10 animate-spin text-primary" />
          </div>
        ) : analysis ? (
          <Tabs defaultValue="summary" className="flex-1 overflow-hidden flex flex-col">
            <TabsList className="w-full justify-start">
              <TabsTrigger value="summary">Summary</TabsTrigger>
              <TabsTrigger value="skills">Skills Analysis</TabsTrigger>
              <TabsTrigger value="experience">Experience</TabsTrigger>
            </TabsList>

            <ScrollArea className="flex-1 mt-4 pr-4">
              {/* --- TAB 1: SUMMARY --- */}
              <TabsContent value="summary" className="space-y-6">
                <div className="flex items-start gap-6 p-4 bg-muted/30 rounded-xl border">
                  <div className="text-center min-w-[100px]">
                    <div className="text-4xl font-bold text-primary">{analysis.detailed_score}</div>
                    <div className="text-xs text-muted-foreground uppercase tracking-wider font-semibold mt-1">Fit Score</div>
                  </div>
                  <div className="flex-1 border-l pl-6">
                    <h4 className="text-sm font-semibold mb-1 flex items-center gap-2">
                      <CheckCircle2 className="h-4 w-4 text-green-600" /> Scoring Logic
                    </h4>
                    <p className="text-sm text-muted-foreground leading-relaxed">{analysis.detailed_validation}</p>
                  </div>
                </div>
                <div className="space-y-3">
                  <h4 className="font-semibold flex items-center gap-2">
                    <Sparkles className="h-4 w-4 text-yellow-500" /> AI Recommendation
                  </h4>
                  <div className="p-4 bg-blue-50/50 dark:bg-blue-950/20 rounded-lg border border-blue-100 dark:border-blue-900 text-sm leading-relaxed">
                    {analysis.detailed_recommendation}
                  </div>
                </div>
              </TabsContent>

              {/* --- TAB 2: SKILLS --- */}
              <TabsContent value="skills" className="space-y-6">
                <div className="grid md:grid-cols-2 gap-6">
                  <div className="space-y-3">
                    <h4 className="font-semibold text-green-700 flex items-center gap-2 bg-green-50 p-2 rounded-md">
                      <CheckCircle2 className="h-4 w-4" /> Matched Skills
                    </h4>
                    <div className="flex flex-wrap gap-2">
                      {analysis.similar_skills?.length > 0 ? (
                        analysis.similar_skills.map((skill: any, i: number) => (
                          <Badge key={i} variant="secondary" className="bg-green-100 text-green-800 hover:bg-green-200 border-green-200">
                            {skill.name}
                          </Badge>
                        ))
                      ) : <p className="text-sm text-muted-foreground italic">No direct matches found.</p>}
                    </div>
                  </div>

                  <div className="space-y-3">
                    <h4 className="font-semibold text-red-700 flex items-center gap-2 bg-red-50 p-2 rounded-md">
                      <XCircle className="h-4 w-4" /> Missing / Gaps
                    </h4>
                    <div className="flex flex-wrap gap-2">
                      {analysis.missing_skills?.length > 0 ? (
                        analysis.missing_skills.map((skill: any, i: number) => (
                          <Badge key={i} variant="outline" className="border-red-200 text-red-700 bg-white">
                            {skill.name}
                          </Badge>
                        ))
                      ) : <p className="text-sm text-muted-foreground italic">No missing skills detected.</p>}
                    </div>
                  </div>
                </div>
              </TabsContent>

              {/* --- TAB 3: EXPERIENCE --- */}
              <TabsContent value="experience" className="space-y-6">
                <div className="space-y-4">
                  {analysis.experiences?.length > 0 ? (
                    analysis.experiences.map((exp: any, i: number) => (
                      <div key={i} className="flex justify-between items-start p-4 border rounded-lg hover:bg-muted/50 transition-colors">
                        <div>
                          <h5 className="font-semibold text-base">{exp.title}</h5>
                          <p className="text-sm text-muted-foreground">{exp.organization}</p>
                        </div>
                        <Badge variant="secondary">{exp.years}</Badge>
                      </div>
                    ))
                  ) : (
                    <div className="text-center py-8 text-muted-foreground">
                      <AlertTriangle className="h-8 w-8 mx-auto mb-2 opacity-50" />
                      <p>No relevant experience extracted.</p>
                    </div>
                  )}
                </div>

                {analysis.education?.length > 0 && (
                  <div className="pt-4 border-t">
                    <h4 className="font-semibold mb-3 flex items-center gap-2">
                      <GraduationCap className="h-4 w-4" /> Education
                    </h4>
                    <ul className="space-y-2">
                      {analysis.education.map((edu: any, i: number) => (
                        <li key={i} className="text-sm flex items-center gap-2">
                          <div className="h-1.5 w-1.5 rounded-full bg-primary" />
                          <span className="font-medium">{edu.degree}</span>
                          {edu.completion_year && <span className="text-muted-foreground">({edu.completion_year})</span>}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </TabsContent>
            </ScrollArea>
          </Tabs>
        ) : (
          <div className="text-center py-12 text-muted-foreground">
            <p>Analysis data not available.</p>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
};

// --- 2. SHORTLISTING HELPERS ---
const STATUS_META: Record<ScreeningStatus, { label: string; className: string }> = {
  shortlisted: { label: "Shortlisted", className: "bg-green-100 text-green-800 border-green-200" },
  on_hold: { label: "On Hold", className: "bg-yellow-100 text-yellow-800 border-yellow-200" },
  rejected: { label: "Rejected", className: "bg-red-100 text-red-800 border-red-200" },
};

// Candidates screened before automatic shortlisting have no status: derive it from the pipeline.
const statusOf = (c: ScreenedCandidate): ScreeningStatus => {
  if (c.screening_status) return c.screening_status;
  if (c.pipeline_status === "on_hold") return "on_hold";
  if (c.pipeline_status === "screened_out" || c.pipeline_status === "rejected") return "rejected";
  return "shortlisted";
};

const resumeOf = (c: ScreenedCandidate) => c.resume_score ?? (c.fit_score != null ? Math.round(c.fit_score * 1000) / 10 : 0);
const finalOf = (c: ScreenedCandidate) => c.final_score ?? resumeOf(c);

const GithubCell = ({ c }: { c: ScreenedCandidate }) => {
  const b = c.github_breakdown;
  if (c.github_score == null) {
    return (
      <div className="text-xs text-muted-foreground">
        Not provided
        {b?.note && <div title={b.username ?? ""}>{b.note}</div>}
      </div>
    );
  }
  return (
    <div className="space-y-1">
      <div className="font-semibold">{c.github_score}/100</div>
      {c.github_username && (
        <a href={`https://github.com/${c.github_username}`} target="_blank" rel="noreferrer"
           className="text-xs text-primary inline-flex items-center gap-1 hover:underline">
          <Github className="h-3 w-3" />{c.github_username}
        </a>
      )}
      {b && (
        <div className="text-[11px] text-muted-foreground leading-tight">
          JD {b.jd_relevance}/30 · Activity {b.recent_activity}/25<br />
          Quality {b.project_quality}/20 · Popularity {b.popularity}/15 · Profile {b.profile}/10
        </div>
      )}
    </div>
  );
};

// --- 3. MAIN COMPONENT ---
export const JobShortlistsTab = () => {
  const [selectedJobId, setSelectedJobId] = useState<string>("");
  const [feedbackModal, setFeedbackModal] = useState<{
    open: boolean;
    candidateId: string | null;
    type: "Approved" | "Rejected";
  }>({ open: false, candidateId: null, type: "Approved" });
  const [feedbackComment, setFeedbackComment] = useState("");
  const [statusTab, setStatusTab] = useState<ScreeningStatus | "all">("shortlisted");

  const queryClient = useQueryClient();

  // Fetch Jobs for the dropdown
  const { data: jobs } = useQuery({
    queryKey: ["jobs"],
    queryFn: api.getJobs,
  });

  // Fetch Candidates for the selected job
  // Every candidate (rejected ones too), split into status tabs below
  const { data: candidates, isLoading } = useQuery<ScreenedCandidate[]>({
    queryKey: ["shortlist", selectedJobId],
    queryFn: () => api.getAllCandidates(selectedJobId),
    enabled: !!selectedJobId,
  });

  const sorted = [...(candidates ?? [])].sort((a, b) => finalOf(b) - finalOf(a));
  const counts = {
    shortlisted: sorted.filter((c) => statusOf(c) === "shortlisted").length,
    on_hold: sorted.filter((c) => statusOf(c) === "on_hold").length,
    rejected: sorted.filter((c) => statusOf(c) === "rejected").length,
    all: sorted.length,
  };
  const visible = statusTab === "all" ? sorted : sorted.filter((c) => statusOf(c) === statusTab);

  const overrideMutation = useMutation({
    mutationFn: (v: { id: number; status: ScreeningStatus }) => api.overrideScreening(v.id, v.status),
    onSuccess: (_res, v) => {
      toast.success(`Moved to ${STATUS_META[v.status].label}`);
      ["shortlist", "pendingRoundStarts", "pendingInterviews"].forEach((k) => queryClient.invalidateQueries({ queryKey: [k] }));
    },
    onError: (e: Error) => toast.error(e.message),
  });

  // Feedback Mutation
  const feedbackMutation = useMutation({
    mutationFn: () => {
      if (!feedbackModal.candidateId) throw new Error("No candidate selected");
      return api.submitFeedback(
        selectedJobId,
        feedbackModal.candidateId,
        feedbackModal.type.toLowerCase(),
        feedbackComment
      );
    },
    onSuccess: () => {
      toast.success(`Candidate ${feedbackModal.type.toLowerCase()} successfully`);
      setFeedbackModal({ open: false, candidateId: null, type: "Approved" });
      setFeedbackComment("");
      queryClient.invalidateQueries({ queryKey: ["shortlist", selectedJobId] });
    },
    onError: () => {
      toast.error("Failed to submit feedback");
    },
  });

  const handleSubmitFeedback = () => {
    if (feedbackComment.trim()) {
      feedbackMutation.mutate();
    }
  };

  const openFeedbackModal = (candidateId: string, type: "Approved" | "Rejected") => {
    setFeedbackModal({ open: true, candidateId, type });
    setFeedbackComment("");
  };

  return (
    <div className="space-y-6">
      {/* Header & Job Selector */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight">Job Shortlists</h2>
          <p className="text-muted-foreground">Review top candidates and AI analysis</p>
        </div>
        <div className="w-full md:w-[300px]">
          <Select value={selectedJobId} onValueChange={setSelectedJobId}>
            <SelectTrigger>
              <SelectValue placeholder="Select a job to view candidates" />
            </SelectTrigger>
            <SelectContent>
              {jobs?.map((job: any) => (
                <SelectItem key={job.job_id} value={job.job_id.toString()}>
                  {job.title}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {/* Main Content */}
      {!selectedJobId ? (
        <Card className="border-dashed">
          <CardContent className="flex flex-col items-center justify-center py-16 text-center">
            <Briefcase className="h-12 w-12 text-muted-foreground mb-4 opacity-50" />
            <h3 className="text-lg font-medium">No Job Selected</h3>
            <p className="text-muted-foreground max-w-sm mt-2">
              Please select a job from the dropdown above to view the AI-ranked shortlist of candidates.
            </p>
          </CardContent>
        </Card>
      ) : isLoading ? (
        <div className="flex justify-center py-20">
          <Loader2 className="h-10 w-10 animate-spin text-primary" />
        </div>
      ) : !candidates || candidates.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-16 text-center">
            <XCircle className="h-12 w-12 text-muted-foreground mb-4 opacity-50" />
            <h3 className="text-lg font-medium">No Candidates Found</h3>
            <p className="text-muted-foreground mt-2">
              There are no candidates applied or shortlisted for this job yet.
            </p>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>Automatic Shortlisting</CardTitle>
            <CardDescription>
              Final score = 70% resume match + 30% GitHub (resume only when there is no GitHub). 70+ Shortlisted, 50-69 On Hold, below 50 Rejected. Sorted by final score.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <Tabs value={statusTab} onValueChange={(v) => setStatusTab(v as ScreeningStatus | "all")}>
              <TabsList>
                <TabsTrigger value="shortlisted">Shortlisted ({counts.shortlisted})</TabsTrigger>
                <TabsTrigger value="on_hold">On Hold ({counts.on_hold})</TabsTrigger>
                <TabsTrigger value="rejected">Rejected ({counts.rejected})</TabsTrigger>
                <TabsTrigger value="all">All ({counts.all})</TabsTrigger>
              </TabsList>
            </Tabs>
            {visible.length === 0 ? (
              <p className="text-center py-10 text-muted-foreground">No candidates in this list.</p>
            ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Rank</TableHead>
                  <TableHead>Candidate</TableHead>
                  <TableHead>Final</TableHead>
                  <TableHead>Resume</TableHead>
                  <TableHead>GitHub</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="min-w-[240px]">AI reason &amp; missing skills</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {visible.map((candidate, index) => {
                  const status = statusOf(candidate);
                  const busy = overrideMutation.isPending && overrideMutation.variables?.id === candidate.candidate_id;
                  return (
                  <TableRow key={candidate.candidate_id}>
                    <TableCell className="font-medium text-muted-foreground">#{index + 1}</TableCell>
                    <TableCell>
                      <div className="font-medium">{candidate.name}</div>
                      <div className="text-xs text-muted-foreground">{candidate.email}</div>
                      {candidate.status_overridden_by && (
                        <Badge variant="outline" className="mt-1 text-[10px] gap-1"
                               title={`By ${candidate.status_overridden_by}${candidate.status_overridden_at ? ` on ${new Date(candidate.status_overridden_at).toLocaleString()}` : ""}`}>
                          <UserCog className="h-3 w-3" />Overridden by HR
                        </Badge>
                      )}
                    </TableCell>
                    <TableCell><span className="text-lg font-bold">{finalOf(candidate)}</span></TableCell>
                    <TableCell>{resumeOf(candidate)}</TableCell>
                    <TableCell><GithubCell c={candidate} /></TableCell>
                    <TableCell>
                      <Badge variant="outline" className={STATUS_META[status].className}>{STATUS_META[status].label}</Badge>
                    </TableCell>
                    <TableCell className="text-xs">
                      {candidate.screening_reason ? (
                        <p className="whitespace-pre-line text-muted-foreground">{candidate.screening_reason}</p>
                      ) : (
                        <p className="text-muted-foreground italic">Screened before automatic shortlisting</p>
                      )}
                      {candidate.missing_skills && candidate.missing_skills.length > 0 && (
                        <div className="flex flex-wrap gap-1 mt-1">
                          {candidate.missing_skills.map((s) => (
                            <Badge key={s} variant="outline" className="text-[10px] border-red-200 text-red-700">{s}</Badge>
                          ))}
                        </div>
                      )}
                    </TableCell>
                    <TableCell className="text-right">
                      <div className="flex flex-col items-end gap-1">
                        <div className="flex items-center gap-1">
                          <AnalysisModal candidate={candidate} />
                          <Button size="sm" variant="ghost" className="h-8 w-8 p-0 text-green-600 hover:text-green-700 hover:bg-green-50"
                                  onClick={() => openFeedbackModal(String(candidate.candidate_id), "Approved")}>
                            <ThumbsUp className="h-4 w-4" /><span className="sr-only">Good match feedback</span>
                          </Button>
                          <Button size="sm" variant="ghost" className="h-8 w-8 p-0 text-red-600 hover:text-red-700 hover:bg-red-50"
                                  onClick={() => openFeedbackModal(String(candidate.candidate_id), "Rejected")}>
                            <ThumbsDown className="h-4 w-4" /><span className="sr-only">Bad match feedback</span>
                          </Button>
                        </div>
                        <div className="flex flex-wrap justify-end gap-1">
                          {status !== "shortlisted" && (
                            <Button size="sm" variant="outline" className="h-7 text-xs border-green-300 text-green-700" disabled={busy}
                                    onClick={() => overrideMutation.mutate({ id: candidate.candidate_id, status: "shortlisted" })}>
                              Move to Shortlist
                            </Button>
                          )}
                          {status !== "on_hold" && (
                            <Button size="sm" variant="outline" className="h-7 text-xs border-yellow-300 text-yellow-700" disabled={busy}
                                    onClick={() => overrideMutation.mutate({ id: candidate.candidate_id, status: "on_hold" })}>
                              Put On Hold
                            </Button>
                          )}
                          {status !== "rejected" && (
                            <Button size="sm" variant="outline" className="h-7 text-xs border-red-300 text-red-700" disabled={busy}
                                    onClick={() => overrideMutation.mutate({ id: candidate.candidate_id, status: "rejected" })}>
                              Reject
                            </Button>
                          )}
                        </div>
                      </div>
                    </TableCell>
                  </TableRow>
                  );
                })}
              </TableBody>
            </Table>
            )}
          </CardContent>
        </Card>
      )}

      {/* FEEDBACK MODAL - RESTORED TO MAIN COMPONENT */}
      <Dialog 
        open={feedbackModal.open} 
        onOpenChange={(isOpen) => !isOpen && setFeedbackModal(prev => ({ ...prev, open: false }))}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{feedbackModal.type === "Approved" ? "Confirm Good Match" : "Reject Candidate"}</DialogTitle>
            <DialogDescription>
              {feedbackModal.type === "Approved" 
                ? "Help the AI learn by confirming why this candidate is a good fit."
                : "Please provide a reason for rejecting this candidate to improve future scoring."}
            </DialogDescription>
          </DialogHeader>
          <Textarea
            placeholder={feedbackModal.type === "Approved" ? "e.g., Strong React skills, relevant experience..." : "e.g., Missing required Python experience..."}
            value={feedbackComment}
            onChange={(e) => setFeedbackComment(e.target.value)}
            rows={4}
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setFeedbackModal(prev => ({ ...prev, open: false }))}>
              Cancel
            </Button>
            <Button
              onClick={handleSubmitFeedback}
              disabled={!feedbackComment.trim() || feedbackMutation.isPending}
              variant={feedbackModal.type === "Approved" ? "default" : "destructive"}
            >
              {feedbackMutation.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                "Submit Feedback"
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
};