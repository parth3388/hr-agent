import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useToast } from "@/hooks/use-toast";
import { CheckCircle2, Loader2, RotateCw } from "lucide-react";

type WorkItem = {
  candidate_round_id: number;
  candidate_id: number;
  candidate_name: string;
  job_title: string;
  round_name: string;
  round_type: "exam" | "technical_interview" | "hr_interview";
  status: string;
  pass_percent: number;
  ai_status: "pending" | "scored" | "failed" | null;
  ai_score: number | null;
};

const REFRESH_KEYS = ["roundDecisions", "pendingInterviews", "pendingRoundStarts", "finalApprovals"];

export const RoundDecisionsTab = () => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [failTarget, setFailTarget] = useState<WorkItem | null>(null);
  const [scoreTarget, setScoreTarget] = useState<WorkItem | null>(null);
  const [score, setScore] = useState("");
  const [notes, setNotes] = useState("");
  const [answers, setAnswers] = useState<any>(null);

  const { data: items, isLoading } = useQuery<WorkItem[]>({
    queryKey: ["roundDecisions"],
    queryFn: api.getRoundDecisions,
    // while the AI is scoring an exam, check again every few seconds
    refetchInterval: (q) => (q.state.data?.some((w) => w.round_type === "exam" && w.ai_status === "pending") ? 5000 : false),
  });

  const refresh = () => REFRESH_KEYS.forEach((k) => queryClient.invalidateQueries({ queryKey: [k] }));

  const announce = (res: any, passed: boolean) => {
    if (passed) {
      toast({ title: "Passed", description: res.next_round ? `Next: ${res.next_round.round_name}` : "Moved to Final Approval" });
    } else {
      toast({ title: "Below the pass mark: candidate rejected", description: "A rejection email was sent" });
    }
    if (res.email_sent === false) {
      toast({
        title: "Email not sent",
        description: "The decision was saved but the email failed. Contact the candidate manually.",
        variant: "destructive",
      });
    }
  };

  const decide = useMutation({
    mutationFn: (v: { id: number; decision: "pass" | "fail" }) => api.decideRound(v.id, v.decision),
    onSuccess: (res, v) => { refresh(); announce(res, v.decision === "pass"); },
    onError: (e: Error) => toast({ title: "Error", description: e.message, variant: "destructive" }),
  });

  const submitScore = useMutation({
    mutationFn: (v: { id: number; score: number; notes: string }) => api.scoreRound(v.id, v.score, v.notes || undefined),
    onSuccess: (res) => {
      refresh();
      setScoreTarget(null);
      announce(res, res.candidate_round?.status === "passed");
    },
    onError: (e: Error) => toast({ title: "Error", description: e.message, variant: "destructive" }),
  });

  const rescore = useMutation({
    mutationFn: (id: number) => api.rescoreRound(id),
    onSuccess: () => { refresh(); toast({ title: "Scoring again", description: "The AI is scoring the answers" }); },
    onError: (e: Error) => toast({ title: "Error", description: e.message, variant: "destructive" }),
  });

  const viewAnswers = async (candidateId: number) => {
    try {
      setAnswers(await api.getCandidateExamResults(String(candidateId)));
    } catch (e: any) {
      toast({ title: "Error", description: e.message, variant: "destructive" });
    }
  };

  const openScore = (w: WorkItem) => { setScoreTarget(w); setScore(""); setNotes(""); };
  const scoreNum = Number(score);
  const scoreValid = score !== "" && Number.isInteger(scoreNum) && scoreNum >= 0 && scoreNum <= 100;

  if (isLoading) {
    return (
      <Card><CardContent className="flex justify-center py-12"><Loader2 className="h-8 w-8 animate-spin text-primary" /></CardContent></Card>
    );
  }

  const statusCell = (w: WorkItem) => {
    if (w.round_type !== "exam") return <Badge variant="outline">waiting for score</Badge>;
    if (w.ai_status === "pending") {
      return <Badge variant="secondary"><Loader2 className="h-3 w-3 mr-1 animate-spin" />AI scoring…</Badge>;
    }
    return <Badge variant="destructive">AI scoring failed</Badge>;
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Round Decisions</CardTitle>
        <CardDescription>
          Enter interview scores; exams are scored by AI. A score at or above the round's pass mark passes automatically.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {!items || items.length === 0 ? (
          <div className="text-center py-12 text-muted-foreground">
            <CheckCircle2 className="h-12 w-12 mx-auto mb-3 opacity-50" />
            <p>No rounds waiting for a decision</p>
          </div>
        ) : (
          <div className="rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Candidate</TableHead>
                  <TableHead>Job</TableHead>
                  <TableHead>Round</TableHead>
                  <TableHead>Pass mark</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((w) => {
                  const fallback = w.round_type === "exam" && w.ai_status !== "pending";
                  return (
                    <TableRow key={w.candidate_round_id}>
                      <TableCell className="font-medium">{w.candidate_name}</TableCell>
                      <TableCell>{w.job_title}</TableCell>
                      <TableCell>{w.round_name}</TableCell>
                      <TableCell>{w.pass_percent}%</TableCell>
                      <TableCell>{statusCell(w)}</TableCell>
                      <TableCell className="text-right space-x-2 whitespace-nowrap">
                        {w.round_type === "exam" && (
                          <Button size="sm" variant="outline" onClick={() => viewAnswers(w.candidate_id)}>View answers</Button>
                        )}
                        {w.round_type !== "exam" && (
                          <Button size="sm" onClick={() => openScore(w)}>Enter score</Button>
                        )}
                        {fallback && (
                          <>
                            <Button size="sm" variant="secondary" disabled={rescore.isPending} onClick={() => rescore.mutate(w.candidate_round_id)}>
                              <RotateCw className="h-3 w-3 mr-1" />Retry scoring
                            </Button>
                            <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ id: w.candidate_round_id, decision: "pass" })}>Pass</Button>
                            <Button size="sm" variant="destructive" disabled={decide.isPending} onClick={() => setFailTarget(w)}>Fail</Button>
                          </>
                        )}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
        )}
      </CardContent>

      <Dialog open={!!scoreTarget} onOpenChange={(o) => !o && setScoreTarget(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Interview score: {scoreTarget?.candidate_name}</DialogTitle>
            <DialogDescription>
              {scoreTarget?.round_name} · pass mark {scoreTarget?.pass_percent}%
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div>
              <label className="text-sm font-medium mb-1 block" htmlFor="interview-score">Score (0-100)</label>
              <Input id="interview-score" type="number" min={0} max={100} value={score} onChange={(e) => setScore(e.target.value)} autoFocus />
              {scoreValid && scoreTarget && (
                <p className={`text-sm mt-1 ${scoreNum >= scoreTarget.pass_percent ? "text-green-600" : "text-destructive"}`}>
                  {scoreNum >= scoreTarget.pass_percent
                    ? "Passes: the next round starts automatically"
                    : "Below the pass mark: the candidate is rejected and emailed"}
                </p>
              )}
            </div>
            <div>
              <label className="text-sm font-medium mb-1 block" htmlFor="interview-notes">Notes (optional)</label>
              <Textarea id="interview-notes" rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setScoreTarget(null)}>Cancel</Button>
            <Button
              disabled={!scoreValid || submitScore.isPending}
              onClick={() => scoreTarget && submitScore.mutate({ id: scoreTarget.candidate_round_id, score: scoreNum, notes })}
            >
              {submitScore.isPending && <Loader2 className="h-4 w-4 mr-2 animate-spin" />}Submit score
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog open={!!failTarget} onOpenChange={(o) => !o && setFailTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Fail {failTarget?.candidate_name}?</AlertDialogTitle>
            <AlertDialogDescription>The candidate is rejected and a rejection email will be sent.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => { if (failTarget) decide.mutate({ id: failTarget.candidate_round_id, decision: "fail" }); setFailTarget(null); }}>
              Fail and send email
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <Dialog open={!!answers} onOpenChange={(o) => !o && setAnswers(null)}>
        <DialogContent className="max-w-2xl max-h-[80vh] overflow-auto">
          <DialogHeader><DialogTitle>Exam answers</DialogTitle></DialogHeader>
          <pre className="text-xs whitespace-pre-wrap">{JSON.stringify(answers, null, 2)}</pre>
        </DialogContent>
      </Dialog>
    </Card>
  );
};
