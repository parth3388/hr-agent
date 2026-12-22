import { CheckCircle2, Circle, XCircle, Clock } from "lucide-react";

export interface TrackerStep {
  name: string;
  round_type: string;
  status: string;
}

interface Props {
  steps: TrackerStep[];
  pipelineStatus: string;
  currentRound: number | null;
  totalRounds: number;
}

const stepState = (status: string): "done" | "current" | "failed" | "upcoming" => {
  if (status === "passed") return "done";
  if (status === "failed") return "failed";
  if (status === "upcoming") return "upcoming";
  return "current";
};

export const RoundTracker = ({ steps, pipelineStatus, currentRound, totalRounds }: Props) => {
  if (pipelineStatus === "legacy" || totalRounds === 0) return null;

  const screenedOut = pipelineStatus === "screened_out";
  const waitingFinal = pipelineStatus === "final_approval";

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
        <span className="flex items-center gap-1 text-green-600">
          {screenedOut ? <XCircle className="h-4 w-4 text-destructive" /> : <CheckCircle2 className="h-4 w-4" />}
          Resume Screening
        </span>
        {steps.map((s, i) => {
          const st = stepState(s.status);
          return (
            <span
              key={i}
              className={
                "flex items-center gap-1 " +
                (st === "done" ? "text-green-600" : st === "failed" ? "text-destructive" : st === "current" ? "text-primary font-medium" : "text-muted-foreground")
              }
            >
              <span aria-hidden>→</span>
              {st === "done" ? <CheckCircle2 className="h-4 w-4" /> : st === "failed" ? <XCircle className="h-4 w-4" /> : st === "current" ? <Clock className="h-4 w-4" /> : <Circle className="h-4 w-4" />}
              {s.name}
            </span>
          );
        })}
        <span className={"flex items-center gap-1 " + (pipelineStatus === "selected" ? "text-green-600" : waitingFinal ? "text-primary font-medium" : "text-muted-foreground")}>
          <span aria-hidden>→</span>
          {pipelineStatus === "selected" ? <CheckCircle2 className="h-4 w-4" /> : waitingFinal ? <Clock className="h-4 w-4" /> : <Circle className="h-4 w-4" />}
          Final Approval
        </span>
      </div>
      {currentRound != null && (
        <p className="text-sm text-muted-foreground">Round {currentRound} of {totalRounds}</p>
      )}
      {pipelineStatus === "selected" && (
        <div className="rounded-md bg-green-50 text-green-700 px-3 py-2 text-sm font-medium">Selected</div>
      )}
      {(pipelineStatus === "rejected" || screenedOut) && (
        <div className="rounded-md bg-red-50 text-red-700 px-3 py-2 text-sm font-medium">Not selected</div>
      )}
    </div>
  );
};
