import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useToast } from "@/hooks/use-toast";
import { api, EMPTY_JOINING_DETAILS, JoiningDetails } from "@/lib/api";
import { Loader2, MapPin } from "lucide-react";

const FIELDS: { key: keyof JoiningDetails; label: string; placeholder: string; type?: string }[] = [
  { key: "onboarding_location", label: "Training location", placeholder: "e.g., Tower B, 3rd floor, Cyber City, Gurugram" },
  { key: "reporting_time", label: "Reporting time", placeholder: "e.g., 10:00 AM" },
  { key: "contact_name", label: "Whom to meet (name)", placeholder: "e.g., Priya Sharma" },
  { key: "contact_email", label: "Contact email", placeholder: "e.g., priya@company.com", type: "email" },
  { key: "contact_phone", label: "Contact phone", placeholder: "e.g., +91 98765 43210" },
];

interface Props {
  value: JoiningDetails;
  onChange: (v: JoiningDetails) => void;
}

/** Day 1 details that go into the selection, offer-accepted and joining-day emails automatically. */
export const JoiningDetailsFields = ({ value, onChange }: Props) => (
  <div className="space-y-3">
    <div>
      <label className="text-sm font-medium block">Joining & training details (optional)</label>
      <p className="text-xs text-muted-foreground">
        Sent automatically to selected candidates: where to go, when, and whom to meet.
      </p>
    </div>
    <div className="grid gap-3 sm:grid-cols-2">
      {FIELDS.map((f) => (
        <div key={f.key} className={f.key === "onboarding_location" ? "sm:col-span-2" : ""}>
          <label className="text-xs text-muted-foreground mb-1 block" htmlFor={`jd-${f.key}`}>{f.label}</label>
          <Input
            id={`jd-${f.key}`}
            type={f.type ?? "text"}
            placeholder={f.placeholder}
            value={value[f.key] ?? ""}
            onChange={(e) => onChange({ ...value, [f.key]: e.target.value || null })}
          />
        </div>
      ))}
    </div>
  </div>
);

/** Edit the joining details of a job that already exists. */
export const JoiningDetailsDialog = ({ jobId, jobTitle }: { jobId: number; jobTitle: string }) => {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<JoiningDetails>(EMPTY_JOINING_DETAILS);
  const { toast } = useToast();
  const { data, isLoading } = useQuery({
    queryKey: ["joiningDetails", jobId],
    queryFn: () => api.getJoiningDetails(jobId),
    enabled: open,
  });
  useEffect(() => {
    if (data) setDraft(data);
  }, [data]);

  const save = useMutation({
    mutationFn: () => api.setJoiningDetails(jobId, draft),
    onSuccess: () => {
      toast({ title: "Joining details saved", description: "They will be included in the automatic emails" });
      setOpen(false);
    },
    onError: (e: Error) => toast({ title: "Could not save", description: e.message, variant: "destructive" }),
  });

  return (
    <>
      <Button
        type="button"
        size="sm"
        variant="ghost"
        className="h-7 px-2 text-xs"
        onClick={(e) => { e.stopPropagation(); setOpen(true); }}
      >
        <MapPin className="h-3 w-3 mr-1" /> Joining details
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle>Joining details: {jobTitle}</DialogTitle>
            <DialogDescription>Used in the selection, offer-accepted and Day 1 emails.</DialogDescription>
          </DialogHeader>
          {isLoading ? (
            <div className="flex justify-center py-6"><Loader2 className="h-6 w-6 animate-spin text-primary" /></div>
          ) : (
            <JoiningDetailsFields value={draft} onChange={setDraft} />
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button disabled={save.isPending || isLoading} onClick={() => save.mutate()}>
              {save.isPending && <Loader2 className="h-4 w-4 mr-2 animate-spin" />}Save
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
};
