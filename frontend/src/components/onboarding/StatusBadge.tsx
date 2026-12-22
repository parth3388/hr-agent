import { Badge } from "@/components/ui/badge";
import { ONBOARDING_STATUS_LABELS, OnboardingStatus } from "@/lib/api";

const STATUS_STYLE: Record<OnboardingStatus, string> = {
  offer_sent: "bg-amber-100 text-amber-800 border-amber-200",
  offer_accepted: "bg-blue-100 text-blue-800 border-blue-200",
  offer_declined: "bg-red-100 text-red-800 border-red-200",
  documents_verified: "bg-indigo-100 text-indigo-800 border-indigo-200",
  joined: "bg-green-100 text-green-800 border-green-200",
  completed: "bg-emerald-100 text-emerald-900 border-emerald-200",
};

export const DOC_STATUS_STYLE: Record<string, string> = {
  uploaded: "bg-amber-100 text-amber-800 border-amber-200",
  approved: "bg-green-100 text-green-800 border-green-200",
  rejected: "bg-red-100 text-red-800 border-red-200",
};

export const StatusBadge = ({ status }: { status: OnboardingStatus }) => (
  <Badge variant="outline" className={STATUS_STYLE[status]}>{ONBOARDING_STATUS_LABELS[status]}</Badge>
);

/** "2027-01-11" -> "11 Jan 2027" without timezone shifts. */
export const formatDate = (iso: string | null) =>
  iso
    ? new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })
    : "—";
