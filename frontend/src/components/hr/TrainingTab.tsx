import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, TrainingModule, TrainingPlan } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useToast } from "@/hooks/use-toast";
import { GraduationCap, Loader2, Plus, Trash2 } from "lucide-react";

const STATUS_LABEL: Record<TrainingPlan["status"], string> = {
  pending_approval: "Pending Approval",
  approved: "Approved",
  in_progress: "In Progress",
  completed: "Completed",
};
const PRIORITY_CLASS = {
  high: "bg-red-100 text-red-700 border-red-200",
  medium: "bg-amber-100 text-amber-700 border-amber-200",
  low: "bg-green-100 text-green-700 border-green-200",
};
const TYPE_LABEL = { course: "Course", project: "Project", mentor_session: "Mentor session" };
const DAYS_PER_WEEK = 5;

const PathBadge = ({ path }: { path: TrainingPlan["path"] }) => (
  <Badge variant={path === "personalised" ? "default" : "secondary"}>
    {path === "personalised" ? "Personalised" : "General"}
  </Badge>
);

// Modules are scheduled one after another, 5 working days per week.
const buildTimeline = (modules: TrainingModule[]) => {
  const weeks: Record<number, TrainingModule[]> = {};
  let start = 0;
  for (const m of modules) {
    const first = Math.floor(start / DAYS_PER_WEEK) + 1;
    const last = Math.floor((start + m.duration_days - 1) / DAYS_PER_WEEK) + 1;
    for (let w = first; w <= last; w++) (weeks[w] ||= []).push(m);
    start += m.duration_days;
  }
  return Object.entries(weeks).map(([w, mods]) => ({ week: Number(w), mods }));
};

const PlanDialog = ({ plan, onClose }: { plan: TrainingPlan; onClose: () => void }) => {
  const { toast } = useToast();
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [current, setCurrent] = useState(plan);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<TrainingModule[]>(plan.modules);
  const editable = current.status === "pending_approval";

  const run = useMutation({
    mutationFn: (fn: () => Promise<TrainingPlan>) => fn(),
    onSuccess: (updated) => {
      setCurrent(updated);
      setDraft(updated.modules);
      setEditing(false);
      queryClient.invalidateQueries({ queryKey: ["trainingPlans"] });
    },
    onError: (e: Error) => toast({ title: "Error", description: e.message, variant: "destructive" }),
  });

  const save = () => {
    if (draft.length === 0 || draft.some((m) => !m.title.trim() || m.duration_days < 1)) {
      toast({ title: "Check modules", description: "Every module needs a title and at least 1 day.", variant: "destructive" });
      return;
    }
    run.mutate(() => api.updateTrainingPlan(current.plan_id, draft));
  };

  const setModule = (i: number, patch: Partial<TrainingModule>) =>
    setDraft(draft.map((m, idx) => (idx === i ? { ...m, ...patch } : m)));

  const shown = editing ? draft : current.modules;
  const onboarding = shown.filter((m) => m.category === "onboarding");
  const gapModules = shown.filter((m) => m.category === "gap");

  const moduleRow = (m: TrainingModule) => {
    const i = shown.indexOf(m);
    if (!editing) {
      return (
        <li key={i} className="flex items-center justify-between text-sm border rounded-md px-3 py-2">
          <span>{m.title} <span className="text-muted-foreground">({TYPE_LABEL[m.type]})</span></span>
          <span className="text-muted-foreground">{m.duration_days} day{m.duration_days > 1 ? "s" : ""}</span>
        </li>
      );
    }
    return (
      <li key={i} className="flex items-center gap-2">
        <Input value={m.title} onChange={(e) => setModule(i, { title: e.target.value })} aria-label="Module title" />
        <Input type="number" min={1} max={30} className="w-20" value={m.duration_days}
          onChange={(e) => setModule(i, { duration_days: Number(e.target.value) })} aria-label="Days" />
        <Button variant="ghost" size="icon" aria-label="Remove module" onClick={() => setDraft(draft.filter((_, idx) => idx !== i))}>
          <Trash2 className="h-4 w-4" />
        </Button>
      </li>
    );
  };

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-3xl max-h-[90vh] overflow-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {current.candidate_name} <PathBadge path={current.path} />
            <Badge variant="outline">{STATUS_LABEL[current.status]}</Badge>
          </DialogTitle>
          <DialogDescription>
            {current.job_title} · {current.total_duration_days} working days in total
          </DialogDescription>
        </DialogHeader>

        {current.summary && <p className="text-sm bg-muted rounded-md p-3">{current.summary}</p>}

        {current.skill_gaps.length > 0 && (
          <section>
            <h4 className="font-semibold mb-2">Skill gaps</h4>
            <ul className="space-y-2">
              {current.skill_gaps.map((g, i) => (
                <li key={i} className="flex items-start gap-2 text-sm">
                  <Badge variant="outline" className={PRIORITY_CLASS[g.priority]}>{g.priority}</Badge>
                  <span><strong>{g.skill}</strong>{g.reason && <span className="text-muted-foreground"> - {g.reason}</span>}</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {gapModules.length > 0 && (
          <section>
            <h4 className="font-semibold mb-2">Personalised modules</h4>
            <ul className="space-y-2">{gapModules.map(moduleRow)}</ul>
          </section>
        )}

        <section>
          <h4 className="font-semibold mb-2">General company onboarding</h4>
          <ul className="space-y-2">{onboarding.map(moduleRow)}</ul>
        </section>

        {editing && (
          <Button variant="outline" size="sm" onClick={() =>
            setDraft([...draft, { title: "", skill: "", duration_days: 1, type: "course", category: "gap" }])}>
            <Plus className="h-4 w-4 mr-2" /> Add module
          </Button>
        )}

        <section>
          <h4 className="font-semibold mb-2">Timeline</h4>
          <div className="space-y-2">
            {buildTimeline(shown.filter((m) => m.title.trim())).map(({ week, mods }) => (
              <div key={week} className="flex gap-3 text-sm">
                <span className="w-16 font-medium shrink-0">Week {week}</span>
                <div className="flex flex-wrap gap-1">
                  {mods.map((m, i) => (
                    <Badge key={i} variant={m.category === "gap" ? "default" : "secondary"} className="font-normal">{m.title}</Badge>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </section>

        {current.status !== "pending_approval" && current.approved_by && (
          <p className="text-xs text-muted-foreground">
            Approved by {current.approved_by}{current.approved_at && ` on ${new Date(current.approved_at).toLocaleString()}`}
          </p>
        )}

        <div className="flex flex-wrap gap-2 pt-2">
          {editable && !editing && (
            <>
              <Button variant="outline" onClick={() => { setDraft(current.modules); setEditing(true); }}>Edit</Button>
              {current.path === "personalised" && (
                <Button variant="outline" disabled={run.isPending}
                  onClick={() => run.mutate(() => api.switchTrainingToGeneral(current.plan_id))}>
                  Switch to General
                </Button>
              )}
              <Button disabled={run.isPending}
                onClick={() => run.mutate(() => api.approveTrainingPlan(current.plan_id, user?.email ?? undefined))}>
                Approve &amp; Assign
              </Button>
            </>
          )}
          {editable && editing && (
            <>
              <Button disabled={run.isPending} onClick={save}>Save changes</Button>
              <Button variant="outline" onClick={() => setEditing(false)}>Cancel</Button>
            </>
          )}
          {current.status === "approved" && (
            <Button disabled={run.isPending} onClick={() => run.mutate(() => api.progressTrainingPlan(current.plan_id))}>Start training</Button>
          )}
          {current.status === "in_progress" && (
            <Button disabled={run.isPending} onClick={() => run.mutate(() => api.progressTrainingPlan(current.plan_id))}>Mark completed</Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
};

export const TrainingTab = () => {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [openId, setOpenId] = useState<number | null>(null);

  const { data: plans, isLoading } = useQuery<TrainingPlan[]>({ queryKey: ["trainingPlans"], queryFn: api.getTrainingPlans });

  const seed = useMutation({
    mutationFn: api.seedTrainingDemo,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["trainingPlans"] }),
    onError: (e: Error) => toast({ title: "Error", description: e.message, variant: "destructive" }),
  });

  if (isLoading) {
    return (
      <Card><CardContent className="flex justify-center py-12"><Loader2 className="h-8 w-8 animate-spin text-primary" /></CardContent></Card>
    );
  }

  const open = plans?.find((p) => p.plan_id === openId);

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><GraduationCap className="h-5 w-5" /> Training</CardTitle>
        <CardDescription>
          Hired candidates get an AI-built training plan. Review and approve it before it is assigned.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {!plans || plans.length === 0 ? (
          <div className="text-center py-12 text-muted-foreground space-y-3">
            <GraduationCap className="h-12 w-12 mx-auto opacity-50" />
            <p>No hired candidates yet. A plan appears here when HR selects a candidate in Final Approvals.</p>
            <Button variant="outline" disabled={seed.isPending} onClick={() => seed.mutate()}>Load demo data</Button>
          </div>
        ) : (
          <div className="rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Candidate</TableHead>
                  <TableHead>Job</TableHead>
                  <TableHead>Path</TableHead>
                  <TableHead>Status</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {plans.map((p) => (
                  <TableRow key={p.plan_id} className="cursor-pointer" onClick={() => setOpenId(p.plan_id)}>
                    <TableCell className="font-medium">{p.candidate_name}</TableCell>
                    <TableCell>{p.job_title}</TableCell>
                    <TableCell><PathBadge path={p.path} /></TableCell>
                    <TableCell><Badge variant="outline">{STATUS_LABEL[p.status]}</Badge></TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </CardContent>
      {open && <PlanDialog key={open.plan_id} plan={open} onClose={() => setOpenId(null)} />}
    </Card>
  );
};
