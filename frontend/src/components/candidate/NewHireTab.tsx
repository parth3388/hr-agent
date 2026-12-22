import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Progress } from "@/components/ui/progress";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useToast } from "@/hooks/use-toast";
import { CalendarDays, CheckCircle2, Clock, Loader2, MapPin, PartyPopper, Upload, UserRound } from "lucide-react";
import { api, DOC_TYPE_LABELS, DOC_TYPES, DocType, Onboarding, OnboardingDetails } from "@/lib/api";
import { DocumentPreviewDialog } from "@/components/onboarding/DocumentPreviewDialog";
import { DOC_STATUS_STYLE, formatDate, StatusBadge } from "@/components/onboarding/StatusBadge";

const MAX_BYTES = 5 * 1024 * 1024;
const ACCEPT = ".pdf,.jpg,.jpeg,.png";

const isoDay = (offsetDays: number) => {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

const useOnboardingMutation = <T,>(fn: (v: T) => Promise<Onboarding>, success: string) => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["myOnboarding"] });
      if (success) toast({ title: success });
    },
    onError: (e: Error) => toast({ title: "Something went wrong", description: e.message, variant: "destructive" }),
  });
};

const JoiningInfo = ({ ob }: { ob: Onboarding }) => {
  const jd = ob.joining_details;
  const contact = [jd.contact_email, jd.contact_phone].filter(Boolean).join(", ");
  const nothing = !jd.onboarding_location && !jd.reporting_time && !jd.contact_name && !contact;
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Your first day</CardTitle>
        <CardDescription>Where to go, when, and whom to meet</CardDescription>
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        <p className="flex items-center gap-2"><CalendarDays className="h-4 w-4 text-muted-foreground" />Joining date: <strong>{formatDate(ob.joining_date)}</strong></p>
        {nothing ? (
          <p className="text-muted-foreground">HR will share the training location, reporting time and whom to meet before you join.</p>
        ) : (
          <>
            {jd.onboarding_location && <p className="flex items-center gap-2"><MapPin className="h-4 w-4 text-muted-foreground" />{jd.onboarding_location}</p>}
            {jd.reporting_time && <p className="flex items-center gap-2"><Clock className="h-4 w-4 text-muted-foreground" />Report at {jd.reporting_time}</p>}
            {(jd.contact_name || contact) && (
              <p className="flex items-center gap-2"><UserRound className="h-4 w-4 text-muted-foreground" />Meet {jd.contact_name ?? "your contact"}{contact ? ` (${contact})` : ""}</p>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
};

const OfferCard = ({ ob }: { ob: Onboarding }) => {
  const [date, setDate] = useState("");
  const [declining, setDeclining] = useState(false);
  const [reason, setReason] = useState("");
  const accept = useOnboardingMutation((d: string) => api.acceptOffer(ob.onboarding_id, d), "Offer accepted. Welcome aboard!");
  const decline = useOnboardingMutation((r: string) => api.declineOffer(ob.onboarding_id, r), "Your answer was sent to HR");
  const min = isoDay(1);
  const max = isoDay(90);
  const dateOk = !!date && date >= min && date <= max;

  return (
    <Card className="border-primary/40">
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><PartyPopper className="h-5 w-5 text-primary" />Congratulations! You have an offer</CardTitle>
        <CardDescription>Choose your joining date to accept, or let us know if you are declining.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="text-sm font-medium mb-1 block" htmlFor="joining-date">Joining date</label>
            <Input id="joining-date" type="date" min={min} max={max} value={date} onChange={(e) => setDate(e.target.value)} className="w-48" />
          </div>
          <Button disabled={!dateOk || accept.isPending} onClick={() => accept.mutate(date)}>
            {accept.isPending && <Loader2 className="h-4 w-4 mr-2 animate-spin" />}Accept offer
          </Button>
          <Button variant="ghost" onClick={() => setDeclining((v) => !v)}>Decline</Button>
        </div>
        {date && !dateOk && <p className="text-sm text-destructive">Pick a date between tomorrow and 90 days from today.</p>}
        {declining && (
          <div className="space-y-2">
            <Textarea placeholder="Reason (optional)" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
            <Button variant="destructive" size="sm" disabled={decline.isPending} onClick={() => decline.mutate(reason.trim())}>
              Decline the offer
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

const DetailsCard = ({ ob }: { ob: Onboarding }) => {
  const [draft, setDraft] = useState<OnboardingDetails>({
    phone: ob.phone, address: ob.address, emergency_name: ob.emergency_name, emergency_phone: ob.emergency_phone,
  });
  useEffect(() => {
    setDraft({ phone: ob.phone, address: ob.address, emergency_name: ob.emergency_name, emergency_phone: ob.emergency_phone });
  }, [ob.phone, ob.address, ob.emergency_name, ob.emergency_phone]);
  const save = useOnboardingMutation((d: OnboardingDetails) => api.updateOnboardingDetails(ob.onboarding_id, d), "Details saved");
  const field = (key: keyof OnboardingDetails, label: string, placeholder: string) => (
    <div>
      <label className="text-xs text-muted-foreground mb-1 block" htmlFor={`nh-${key}`}>{label}</label>
      <Input id={`nh-${key}`} placeholder={placeholder} value={draft[key] ?? ""} onChange={(e) => setDraft({ ...draft, [key]: e.target.value || null })} />
    </div>
  );
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Personal details</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          {field("phone", "Phone", "+91 90000 00000")}
          {field("emergency_name", "Emergency contact name", "Name")}
          {field("emergency_phone", "Emergency contact phone", "+91 90000 00000")}
        </div>
        <div>
          <label className="text-xs text-muted-foreground mb-1 block" htmlFor="nh-address">Current address</label>
          <Textarea id="nh-address" rows={2} value={draft.address ?? ""} onChange={(e) => setDraft({ ...draft, address: e.target.value || null })} />
        </div>
        <Button size="sm" disabled={save.isPending} onClick={() => save.mutate(draft)}>
          {save.isPending && <Loader2 className="h-4 w-4 mr-2 animate-spin" />}Save details
        </Button>
      </CardContent>
    </Card>
  );
};

const DocumentsCard = ({ ob }: { ob: Onboarding }) => {
  const { toast } = useToast();
  const inputRef = useRef<HTMLInputElement>(null);
  const [target, setTarget] = useState<DocType | null>(null);
  const [preview, setPreview] = useState<{ onboardingId: number; docType: DocType; filename?: string } | null>(null);
  const upload = useOnboardingMutation(
    (v: { docType: DocType; file: File }) => api.uploadDocument(ob.onboarding_id, v.docType, v.file),
    "Document uploaded"
  );

  const pick = (docType: DocType) => {
    setTarget(docType);
    inputRef.current?.click();
  };
  const onFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !target) return;
    if (!/\.(pdf|jpe?g|png)$/i.test(file.name)) {
      toast({ title: "Only PDF, JPG or PNG files", variant: "destructive" });
      return;
    }
    if (file.size > MAX_BYTES) {
      toast({ title: "File is larger than 5 MB", variant: "destructive" });
      return;
    }
    upload.mutate({ docType: target, file });
  };

  const approved = ob.documents.filter((d) => d.status === "approved").length;
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Documents</CardTitle>
        <CardDescription>PDF, JPG or PNG, up to 5 MB each · {approved}/{DOC_TYPES.length} approved</CardDescription>
      </CardHeader>
      <CardContent>
        <input ref={inputRef} type="file" accept={ACCEPT} className="hidden" onChange={onFile} />
        <div className="rounded-md border divide-y">
          {DOC_TYPES.map((t) => {
            const doc = ob.documents.find((d) => d.doc_type === t);
            const busy = upload.isPending && upload.variables?.docType === t;
            return (
              <div key={t} className="p-3 flex items-center justify-between gap-3">
                <div>
                  <span className="text-sm font-medium">{DOC_TYPE_LABELS[t]}</span>
                  {doc ? (
                    <Badge variant="outline" className={`ml-2 ${DOC_STATUS_STYLE[doc.status]}`}>
                      {doc.status === "uploaded" ? "waiting for review" : doc.status}
                    </Badge>
                  ) : (
                    <span className="ml-2 text-xs text-muted-foreground">not uploaded</span>
                  )}
                  {doc?.status === "rejected" && doc.reject_reason && (
                    <p className="text-xs text-destructive mt-1">Please upload again: {doc.reject_reason}</p>
                  )}
                </div>
                <div className="flex gap-2">
                  {doc && (
                    <Button size="sm" variant="ghost" onClick={() => setPreview({ onboardingId: ob.onboarding_id, docType: t, filename: doc.filename })}>View</Button>
                  )}
                  {doc?.status !== "approved" && (
                    <Button size="sm" variant={doc ? "outline" : "default"} disabled={upload.isPending} onClick={() => pick(t)}>
                      {busy ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <Upload className="h-4 w-4 mr-1" />}
                      {doc ? "Re-upload" : "Upload"}
                    </Button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </CardContent>
      <DocumentPreviewDialog target={preview} onClose={() => setPreview(null)} />
    </Card>
  );
};

const TrainingCard = ({ ob }: { ob: Onboarding }) => {
  const toggle = useOnboardingMutation((i: number) => api.toggleTrainingModule(ob.onboarding_id, i), "");
  const t = ob.training;
  const canTick = t && (t.status === "approved" || t.status === "in_progress");
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Training</CardTitle>
        {t && <CardDescription>{t.done}/{t.total} modules done</CardDescription>}
      </CardHeader>
      <CardContent className="space-y-3">
        {!t ? (
          <p className="text-sm text-muted-foreground">Your training plan is being prepared.</p>
        ) : t.status === "pending_approval" ? (
          <p className="text-sm text-muted-foreground">HR is reviewing your training plan. It will appear here once approved.</p>
        ) : (
          <>
            <Progress value={t.total ? (t.done / t.total) * 100 : 0} />
            {t.status === "completed" && (
              <p className="text-sm text-green-700 flex items-center gap-2"><CheckCircle2 className="h-4 w-4" />Training complete. Well done!</p>
            )}
            <ul className="space-y-2">
              {t.modules.map((m, i) => (
                <li key={i} className="flex items-start gap-3">
                  <Checkbox
                    id={`module-${i}`}
                    checked={m.done}
                    disabled={!canTick || toggle.isPending}
                    onCheckedChange={() => toggle.mutate(i)}
                    className="mt-0.5"
                  />
                  <label htmlFor={`module-${i}`} className="text-sm">
                    <span className={m.done ? "line-through text-muted-foreground" : ""}>{m.title}</span>
                    <span className="block text-xs text-muted-foreground">{m.skill} · {m.duration_days} day(s) · {m.type.replace("_", " ")}</span>
                  </label>
                </li>
              ))}
            </ul>
          </>
        )}
      </CardContent>
    </Card>
  );
};

export const NewHireTab = ({ onboardings }: { onboardings: Onboarding[] }) => (
  <div className="space-y-8">
    {onboardings.map((ob) => (
      <section key={ob.onboarding_id} className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-xl font-semibold">{ob.job_title}</h2>
          <StatusBadge status={ob.status} />
        </div>
        {ob.status === "offer_sent" && <OfferCard ob={ob} />}
        {ob.status === "offer_declined" ? (
          <Card><CardContent className="py-6 text-sm text-muted-foreground">You declined this offer. Thank you for letting us know.</CardContent></Card>
        ) : (
          <div className="grid gap-4 lg:grid-cols-2">
            <JoiningInfo ob={ob} />
            {ob.status !== "offer_sent" && <DocumentsCard ob={ob} />}
            {ob.status !== "offer_sent" && <DetailsCard ob={ob} />}
            {ob.status !== "offer_sent" && <TrainingCard ob={ob} />}
          </div>
        )}
      </section>
    ))}
  </div>
);
