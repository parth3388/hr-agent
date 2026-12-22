import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useToast } from "@/hooks/use-toast";
import { CheckCircle2, Loader2 } from "lucide-react";

export const RoundDecisionsTab = () => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [failTarget, setFailTarget] = useState<any>(null);
  const [answers, setAnswers] = useState<any>(null);

  const { data: items, isLoading } = useQuery({ queryKey: ["roundDecisions"], queryFn: api.getRoundDecisions });

  const decide = useMutation({
    mutationFn: (v: { id: number; decision: "pass" | "fail" }) => api.decideRound(v.id, v.decision),
    onSuccess: (res, v) => {
      ["roundDecisions", "pendingInterviews", "pendingRoundStarts", "finalApprovals"].forEach((k) =>
        queryClient.invalidateQueries({ queryKey: [k] })
      );
      if (v.decision === "pass") {
        toast({
          title: "Passed",
          description: res.next_round
            ? `Next: ${res.next_round.round_name}`
            : "Moved to Final Approval",
        });
      } else {
        toast({ title: "Candidate rejected", description: "A rejection email was sent" });
      }
      if (res.email_sent === false) {
        toast({
          title: "Email not sent",
          description: "The decision was saved but the email failed. Contact the candidate manually.",
          variant: "destructive",
        });
      }
    },
    onError: (e: Error) => toast({ title: "Error", description: e.message, variant: "destructive" }),
  });

  const viewAnswers = async (candidateId: number) => {
    try {
      setAnswers(await api.getCandidateExamResults(String(candidateId)));
    } catch (e: any) {
      toast({ title: "Error", description: e.message, variant: "destructive" });
    }
  };

  if (isLoading) {
    return (
      <Card><CardContent className="flex justify-center py-12"><Loader2 className="h-8 w-8 animate-spin text-primary" /></CardContent></Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Round Decisions</CardTitle>
        <CardDescription>Pass or fail candidates whose round is done</CardDescription>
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
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((w: any) => (
                  <TableRow key={w.candidate_round_id}>
                    <TableCell className="font-medium">{w.candidate_name}</TableCell>
                    <TableCell>{w.job_title}</TableCell>
                    <TableCell>{w.round_name}</TableCell>
                    <TableCell><Badge variant="outline">{w.status.replace("_", " ")}</Badge></TableCell>
                    <TableCell className="text-right space-x-2">
                      {w.round_type === "exam" && (
                        <Button size="sm" variant="outline" onClick={() => viewAnswers(w.candidate_id)}>View answers</Button>
                      )}
                      <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ id: w.candidate_round_id, decision: "pass" })}>Pass</Button>
                      <Button size="sm" variant="destructive" disabled={decide.isPending} onClick={() => setFailTarget(w)}>Fail</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </CardContent>

      <AlertDialog open={!!failTarget} onOpenChange={(o) => !o && setFailTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Fail {failTarget?.candidate_name}?</AlertDialogTitle>
            <AlertDialogDescription>The candidate is rejected and a rejection email will be sent.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => { decide.mutate({ id: failTarget.candidate_round_id, decision: "fail" }); setFailTarget(null); }}>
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
