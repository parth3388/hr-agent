import { useEffect, useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Loader2 } from "lucide-react";
import { api, DOC_TYPE_LABELS, DocType } from "@/lib/api";

interface Props {
  target: { onboardingId: number; docType: DocType; filename?: string } | null;
  onClose: () => void;
}

/** Shows an uploaded PDF/JPG/PNG. The file is fetched with the login token and shown from a blob URL. */
export const DocumentPreviewDialog = ({ target, onClose }: Props) => {
  const [file, setFile] = useState<{ url: string; type: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!target) return;
    let url: string | null = null;
    let cancelled = false;
    setFile(null);
    setError(null);
    api
      .downloadDocument(target.onboardingId, target.docType)
      .then((blob) => {
        if (cancelled) return;
        url = URL.createObjectURL(blob);
        setFile({ url, type: blob.type });
      })
      .catch((e: Error) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [target]);

  return (
    <Dialog open={!!target} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle>
            {target ? DOC_TYPE_LABELS[target.docType] : ""}
            {target?.filename ? <span className="text-sm font-normal text-muted-foreground"> · {target.filename}</span> : null}
          </DialogTitle>
        </DialogHeader>
        {error ? (
          <p className="text-sm text-destructive">{error}</p>
        ) : !file ? (
          <div className="flex justify-center py-12"><Loader2 className="h-8 w-8 animate-spin text-primary" /></div>
        ) : file.type === "application/pdf" ? (
          <iframe title="Document" src={file.url} className="w-full h-[70vh] rounded border" />
        ) : (
          <img src={file.url} alt="Uploaded document" className="max-h-[70vh] mx-auto rounded border" />
        )}
        {file && (
          <a href={file.url} download={target?.filename} className="text-sm text-primary underline">Download</a>
        )}
      </DialogContent>
    </Dialog>
  );
};
