import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/hooks/use-toast";
import { CheckCircle2, Circle, Loader2, PlayCircle, UserCheck } from "lucide-react";
import {
  api, DOC_TYPE_LABELS, DOC_TYPES, DocType, Onboarding, ONBOARDING_STATUS_LABELS, OnboardingStatus,
} from "@/lib/api";
import { DocumentPreviewDialog } from "@/components/onboarding/DocumentPreviewDialog";

const STATUS_STYLE: Record<OnboardingStatus, string> = {
  offer_sent: "bg-amber-100 text-amber-800 border-amber-200",
  offer_accepted: "bg-blue-100 text-blue-800 border-blue-200",
  offer_declined: "bg-red-100 text-red-800 border-red-200",
  documents_verified: "bg-indigo-100 text-indigo-800 border-indigo-200",
  joined: "bg-green-100 text-green-800 border-green-200",
  completed: "bg-emerald-100 text-emerald-900 border-emerald-200",
};

const DOC_STATUS_STYLE: Record<string, string> = {
  uploaded: "bg-amber-100 text-amber-800 border-amber-200",
  approved: "bg-green-100 text-green-800 border-green-200",
  rejected: "bg-red-100 text-red-800 border-red-200",
};

export const StatusBadge = ({ status }: { status: OnboardingStatus }) => (
  <Badge variant="outline" className={STATUS_STYLE[status]}>{ONBOARDING_STATUS_LABELS[status]}</Badge>
);

const approvedCount = (ob: Onboarding) => ob.documents.filter((d) => d.status === "approved").length;

const formatDate = (iso: string | null) =>
  iso ? new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—";

export const OnboardingTab = () => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [rejecting, setRejecting] = useState<{ docType: DocType; reason: string } | null>(null);
  const [preview, setPreview] = useState<{ onboardingId: number; docType: DocType; filename?: string } | null>(null);

  const { data: onboardings, isLoading } = useQuery({ queryKey: ["onboardings"], queryFn: api.getOnboardings });
  const selected = onboardings?.find((o) => o.onboarding_id === selectedId) ?? null;

  const onDone = (title: string) => () => {
    queryClient.invalidateQueries({ queryKey: ["onboardings"] });
    toast({ title });
  };
  const onError = (e: Error) => toast({ title: "Error", description: e.message, variant: "destructive" });

  const approve = useMutation({
    mutationFn: (v: { id: number; docType: DocType }) => api.approveDocument(v.id, v.docType),
    onSuccess: onDone("Document approved"),
    onError,
  });
  const reject = useMutation({
    mutationFn: (v: { id: number; docType: DocType; reason: string }) => api.rejectDocument(v.id, v.docType, v.reason),
    onSuccess: () => { setRejecting(null); onDone("Document rejected, the new hire was emailed")(); },
    onError,
  });
  const runNow = useMutation({
    mutationFn: api.runAutomation,
    onSuccess: (counts) => {
      queryClient.invalidateQueries({ queryKey: ["onboardings"] });
      const total = Object.values(counts).reduce((a, b) => a + b, 0);
      toast({ title: "Automation ran", description: total ? `${total} email(s) or invite(s) sent` : "Nothing was due" });
    },
    onError,
  });

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-4 space-y-0">
        <div>
          <CardTitle className="flex items-center gap-2"><UserCheck className="h-5 w-5" />Onboarding</CardTitle>
          <CardDescription>
            New hires after selection: offer, documents and training. Reminders, Day 1 invites and the daily summary run automatically.
          </CardDescription>
        </div>
        <Button variant="outline" size="sm" disabled={runNow.isPending} onClick={() => runNow.mutate()}>
          {runNow.isPending ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <PlayCircle className="h-4 w-4 mr-2" />}
          Run automation now
        </Button>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <div className="flex justify-center py-12"><Loader2 className="h-8 w-8 animate-spin text-primary" /></div>
        ) : !onboardings || onboardings.length === 0 ? (
          <div className="text-center py-12 text-muted-foreground">
            <UserCheck className="h-12 w-12 mx-auto mb-3 opacity-50" />
            <p>No new hires yet. Selected candidates appear here.</p>
          </div>
        ) : (
          <div className="rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>New hire</TableHead>
                  <TableHead>Job</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Joining date</TableHead>
                  <TableHead>Documents</TableHead>
                  <TableHead>Training</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {onboardings.map((ob) => {
                  const toReview = ob.documents.filter((d) => d.status === "uploaded").length;
                  return (
                    <TableRow key={ob.onboarding_id}>
                      <TableCell>
                        <div className="font-medium">{ob.candidate_name}</div>
                        <div className="text-xs text-muted-foreground">{ob.candidate_email}</div>
                      </TableCell>
                      <TableCell>{ob.job_title}</TableCell>
                      <TableCell><StatusBadge status={ob.status} /></TableCell>
                      <TableCell>{formatDate(ob.joining_date)}</TableCell>
                      <TableCell>
                        {approvedCount(ob)}/{DOC_TYPES.length} approved
                        {toReview > 0 && <Badge variant="secondary" className="ml-2">{toReview} to review</Badge>}
                      </TableCell>
                      <TableCell>{ob.training ? `${ob.training.done}/${ob.training.total}` : "—"}</TableCell>
                      <TableCell className="text-right">
                        <Button size="sm" variant="outline" onClick={() => { setSelectedId(ob.onboarding_id); setRejecting(null); }}>Open</Button>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
        )}
      </CardContent>

      <Dialog open={!!selected} onOpenChange={(o) => !o && setSelectedId(null)}>
        <DialogContent className="max-w-3xl max-h-[85vh] overflow-auto">
          {selected && (
            <>
              <DialogHeader>
                <DialogTitle className="flex items-center gap-3">{selected.candidate_name} <StatusBadge status={selected.status} /></DialogTitle>
                <DialogDescription>{selected.job_title} · {selected.candidate_email}</DialogDescription>
              </DialogHeader>

              <div className="grid gap-4 sm:grid-cols-2 text-sm">
                <section className="space-y-1">
                  <h4 className="font-semibold">Offer</h4>
                  <p>Joining date: {formatDate(selected.joining_date)}</p>
                  {selected.decline_reason && <p>Decline reason: {selected.decline_reason}</p>}
                  <p className="text-muted-foreground">
                    Reports to {selected.joining_details.contact_name ?? "—"} at {selected.joining_details.reporting_time ?? "—"},{" "}
                    {selected.joining_details.onboarding_location ?? "location not set"}
                  </p>
                </section>
                <section className="space-y-1">
                  <h4 className="font-semibold">Personal details</h4>
                  <p>Phone: {selected.phone ?? "—"}</p>
                  <p>Address: {selected.address ?? "—"}</p>
                  <p>Emergency contact: {selected.emergency_name ?? "—"} {selected.emergency_phone ? `(${selected.emergency_phone})` : ""}</p>
                </section>
              </div>

              <section className="space-y-2">
                <h4 className="font-semibold text-sm">Documents</h4>
                <div className="rounded-md border divide-y">
                  {DOC_TYPES.map((t) => {
                    const doc = selected.documents.find((d) => d.doc_type === t);
                    const isRejecting = rejecting?.docType === t;
                    return (
                      <div key={t} className="p-3 space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <div>
                            <span className="font-medium text-sm">{DOC_TYPE_LABELS[t]}</span>
                            {doc ? (
                              <Badge variant="outline" className={`ml-2 ${DOC_STATUS_STYLE[doc.status]}`}>{doc.status}</Badge>
                            ) : (
                              <span className="ml-2 text-xs text-muted-foreground">not uploaded</span>
                            )}
                            {doc?.reject_reason && <p className="text-xs text-destructive mt-1">Reason: {doc.reject_reason}</p>}
                          </div>
                          {doc && (
                            <div className="flex gap-2">
                              <Button size="sm" variant="outline" onClick={() => setPreview({ onboardingId: selected.onboarding_id, docType: t, filename: doc.filename })}>View</Button>
                              {doc.status === "uploaded" && (
                                <>
                                  <Button size="sm" disabled={approve.isPending} onClick={() => approve.mutate({ id: selected.onboarding_id, docType: t })}>Approve</Button>
                                  <Button size="sm" variant="destructive" onClick={() => setRejecting({ docType: t, reason: "" })}>Reject</Button>
                                </>
                              )}
                            </div>
                          )}
                        </div>
                        {isRejecting && (
                          <div className="flex gap-2">
                            <Input
                              autoFocus
                              placeholder="Reason (sent to the new hire), e.g. photo is blurry"
                              value={rejecting.reason}
                              onChange={(e) => setRejecting({ docType: t, reason: e.target.value })}
                            />
                            <Button
                              size="sm"
                              variant="destructive"
                              disabled={!rejecting.reason.trim() || reject.isPending}
                              onClick={() => reject.mutate({ id: selected.onboarding_id, docType: t, reason: rejecting.reason.trim() })}
                            >
                              Send
                            </Button>
                            <Button size="sm" variant="ghost" onClick={() => setRejecting(null)}>Cancel</Button>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </section>

              <section className="space-y-2">
                <h4 className="font-semibold text-sm">
                  Training {selected.training && <span className="font-normal text-muted-foreground">({selected.training.done}/{selected.training.total} done · {selected.training.status.replace("_", " ")})</span>}
                </h4>
                {!selected.training ? (
                  <p className="text-sm text-muted-foreground">The training plan is being prepared.</p>
                ) : (
                  <ul className="space-y-1 text-sm">
                    {selected.training.modules.map((m, i) => (
                      <li key={i} className="flex items-center gap-2">
                        {m.done ? <CheckCircle2 className="h-4 w-4 text-green-600" /> : <Circle className="h-4 w-4 text-muted-foreground" />}
                        <span className={m.done ? "line-through text-muted-foreground" : ""}>{m.title}</span>
                        <span className="text-xs text-muted-foreground">· {m.duration_days} day(s)</span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </>
          )}
        </DialogContent>
      </Dialog>

      <DocumentPreviewDialog target={preview} onClose={() => setPreview(null)} />
    </Card>
  );
};
