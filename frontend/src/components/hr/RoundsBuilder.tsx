import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { ROUND_TYPE_LABELS, RoundType } from "@/lib/api";

export type RoundDraft = { round_type: RoundType; name: string };

export const DEFAULT_ROUND_DRAFTS: RoundDraft[] = [
  { round_type: "exam", name: "Online Exam" },
  { round_type: "technical_interview", name: "Technical Interview" },
  { round_type: "hr_interview", name: "HR Interview" },
];

const MAX_ROUNDS = 6;

interface Props {
  value: RoundDraft[];
  onChange: (v: RoundDraft[]) => void;
}

export const RoundsBuilder = ({ value, onChange }: Props) => {
  const update = (i: number, patch: Partial<RoundDraft>) =>
    onChange(value.map((r, idx) => (idx === i ? { ...r, ...patch } : r)));

  const move = (i: number, dir: -1 | 1) => {
    const j = i + dir;
    if (j < 0 || j >= value.length) return;
    const next = [...value];
    [next[i], next[j]] = [next[j], next[i]];
    onChange(next);
  };

  const preview = ["Resume Screening", ...value.map((r) => r.name.trim() || ROUND_TYPE_LABELS[r.round_type]), "Final Approval"];

  return (
    <div className="space-y-3">
      <label className="text-sm font-medium block">Hiring Rounds (after resume screening)</label>
      {value.map((r, i) => (
        <div key={i} className="flex items-center gap-2">
          <span className="text-sm text-muted-foreground w-5">{i + 1}.</span>
          <select
            aria-label={`Round ${i + 1} type`}
            className="h-10 rounded-md border border-input bg-background px-2 text-sm"
            value={r.round_type}
            onChange={(e) => update(i, { round_type: e.target.value as RoundType })}
          >
            {(Object.keys(ROUND_TYPE_LABELS) as RoundType[]).map((t) => (
              <option key={t} value={t}>{ROUND_TYPE_LABELS[t]}</option>
            ))}
          </select>
          <Input
            aria-label={`Round ${i + 1} name`}
            placeholder={ROUND_TYPE_LABELS[r.round_type]}
            value={r.name}
            onChange={(e) => update(i, { name: e.target.value })}
            className="flex-1"
          />
          <Button type="button" variant="ghost" size="icon" aria-label="Move up" disabled={i === 0} onClick={() => move(i, -1)}>
            <ArrowUp className="h-4 w-4" />
          </Button>
          <Button type="button" variant="ghost" size="icon" aria-label="Move down" disabled={i === value.length - 1} onClick={() => move(i, 1)}>
            <ArrowDown className="h-4 w-4" />
          </Button>
          <Button type="button" variant="ghost" size="icon" aria-label="Remove round" disabled={value.length <= 1} onClick={() => onChange(value.filter((_, idx) => idx !== i))}>
            <Trash2 className="h-4 w-4" />
          </Button>
        </div>
      ))}
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={value.length >= MAX_ROUNDS}
        onClick={() => onChange([...value, { round_type: "technical_interview", name: "" }])}
      >
        <Plus className="h-4 w-4 mr-2" /> Add round {value.length >= MAX_ROUNDS && "(max 6)"}
      </Button>
      <p className="text-xs text-muted-foreground">{preview.join(" → ")}</p>
    </div>
  );
};
