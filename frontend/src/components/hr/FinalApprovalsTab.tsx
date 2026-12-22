import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { useToast } from "@/hooks/use-toast";
import { CheckCircle2, Loader2 } from "lucide-react";

export const FinalApprovalsTab = () => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [rejectTarget, setRejectTarget] = useState<any>(null);

  const { data: items, isLoading } = useQuery({ queryKey: ["finalApprovals"], queryFn: api.getFinalApprovals });

  const decide = useMutation({
    mutationFn: (v: { id: number; decision: "select" | "reject" }) => api.finalDecision(v.id, v.decision, notes[v.id]),
    onSuccess: (res, v) => {
      queryClient.invalidateQueries({ queryKey: ["finalApprovals"] });
      toast({ title: v.decision === "select" ? "Candidate selected" : "Candidate rejected" });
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

  if (isLoading) {
    return (
      <Card><CardContent className="flex justify-center py-12"><Loader2 className="h-8 w-8 animate-spin text-primary" /></CardContent></Card>
    );
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Final Approvals</CardTitle>
          <CardDescription>Candidates who cleared every round. Select sends the offer email.</CardDescription>
        </CardHeader>
      </Card>
      {!items || items.length === 0 ? (
        <Card><CardContent className="text-center py-12 text-muted-foreground">
          <CheckCircle2 className="h-12 w-12 mx-auto mb-3 opacity-50" />
          <p>Nobody is waiting for final approval</p>
        </CardContent></Card>
      ) : (
        items.map((c: any) => (
          <Card key={c.candidate_id}>
            <CardHeader>
              <CardTitle className="flex items-center justify-between">
                <span>{c.candidate_name} <span className="text-sm font-normal text-muted-foreground">for {c.job_title}</span></span>
                {c.fit_score != null && <Badge>Fit {(c.fit_score * 100).toFixed(0)}%</Badge>}
              </CardTitle>
              {c.detailed_score && <CardDescription>Detailed score: {c.detailed_score}</CardDescription>}
            </CardHeader>
            <CardContent className="space-y-3">
              <ul className="text-sm space-y-1">
                {c.rounds.map((r: any) => (
                  <li key={r.candidate_round_id}>
                    <span className="font-medium">{r.round_name}</span>: {r.status}
                    {r.decision_notes && <span className="text-muted-foreground"> - {r.decision_notes}</span>}
                  </li>
                ))}
              </ul>
              <Textarea
                placeholder="Notes (optional)"
                value={notes[c.candidate_id] ?? ""}
                onChange={(e) => setNotes({ ...notes, [c.candidate_id]: e.target.value })}
              />
              <div className="flex gap-2">
                <Button disabled={decide.isPending} onClick={() => decide.mutate({ id: c.candidate_id, decision: "select" })}>Select</Button>
                <Button variant="destructive" disabled={decide.isPending} onClick={() => setRejectTarget(c)}>Reject</Button>
              </div>
            </CardContent>
          </Card>
        ))
      )}
      <AlertDialog open={!!rejectTarget} onOpenChange={(o) => !o && setRejectTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Reject {rejectTarget?.candidate_name}?</AlertDialogTitle>
            <AlertDialogDescription>A rejection email will be sent.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => { decide.mutate({ id: rejectTarget.candidate_id, decision: "reject" }); setRejectTarget(null); }}>
              Reject and send email
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};
