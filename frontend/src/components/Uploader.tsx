"use client";

import Link from "next/link";
import { useRef, useState } from "react";

import { BatchProgress } from "@/components/BatchProgress";
import { FileBadge } from "@/components/FileBadge";
import { AlertIcon, CrossIcon, UploadIcon } from "@/components/Icons";
import { errorMessage } from "@/lib/client";
import {
  ACCEPTED_EXTENSIONS,
  MAX_FILES_PER_REQUEST,
  chunk,
  formatBytes,
  rejectReason,
} from "@/lib/format";
import type { UploadResponse } from "@/lib/types";
import { button, buttonQuiet, card, link, muted } from "@/lib/ui";

/** XMLHttpRequest is used because it reports how much of the upload has been sent. */
function upload(files: File[], onProgress: (sent: number) => void): Promise<UploadResponse> {
  return new Promise((resolve, reject) => {
    const body = new FormData();
    for (const file of files) body.append("files", file);
    const request = new XMLHttpRequest();
    request.open("POST", "/api/backend/documents");
    request.responseType = "json";
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    };
    request.onload = () => {
      if (request.status === 202) resolve(request.response as UploadResponse);
      else reject(new Error(errorMessage(request.response, request.status)));
    };
    request.onerror = () => reject(new Error("The upload was interrupted."));
    request.send(body);
  });
}

export function Uploader({ initialBatches }: { initialBatches: string[] }) {
  const [files, setFiles] = useState<File[]>([]);
  const [batches, setBatches] = useState(initialBatches);
  const [sending, setSending] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  const accepted = files.filter((file) => !rejectReason(file.name, file.size));

  function add(list: FileList | null) {
    if (list) setFiles((current) => [...current, ...Array.from(list)]);
    setError(null);
  }

  async function submit() {
    setError(null);
    const groups = chunk(accepted, MAX_FILES_PER_REQUEST);
    let known = batches;
    try {
      for (const [index, group] of groups.entries()) {
        setSending(Math.round((index / groups.length) * 100));
        const result = await upload(group, (sent) =>
          setSending(Math.round(((index + sent) / groups.length) * 100)),
        );
        known = [result.batch_id, ...known].slice(0, 10);
        setBatches(known);
        // Keep progress visible after a page reload.
        window.history.replaceState(null, "", `/?batch=${known.join(",")}`);
        setFiles((current) => current.filter((file) => !group.includes(file)));
      }
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setSending(null);
    }
  }

  return (
    <div className="space-y-6">
      {/* The animated gradient edge is the wrapper; the drop area sits inside it. */}
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          add(event.dataTransfer.files);
        }}
        className={`rounded-3xl bg-linear-to-r from-brand-500 via-busy to-sheet p-0.5 shadow-lg shadow-brand-100 transition ${
          dragging ? "scale-[1.02] shadow-2xl" : ""
        }`}
      >
        <div
          className={`flex flex-col items-center gap-4 rounded-[22px] px-6 py-10 text-center transition ${
            dragging ? "bg-brand-50" : "bg-white"
          }`}
        >
          <span
            className={`flex size-16 items-center justify-center rounded-full bg-linear-to-br from-brand-100 to-busy-soft text-brand-600 ${
              dragging ? "animate-bounce" : "animate-float"
            }`}
          >
            <UploadIcon className="size-8" />
          </span>
          <p className="text-lg font-semibold">
            {dragging ? "Drop to add them" : "Drag files here"}
          </p>
          <button type="button" className={buttonQuiet} onClick={() => picker.current?.click()}>
            Choose files
          </button>
          <ul className="flex flex-wrap justify-center gap-2 text-xs font-semibold" aria-label="Accepted file types">
            <li className="rounded-full bg-pdf/12 px-3 py-1 text-pdf">PDF</li>
            <li className="rounded-full bg-image/12 px-3 py-1 text-[#b04a12]">JPG · PNG · TIFF</li>
            <li className="rounded-full bg-sheet/15 px-3 py-1 text-[#0f7a63]">XLSX · XLS · CSV</li>
          </ul>
          <input
            ref={picker}
            type="file"
            multiple
            accept={ACCEPTED_EXTENSIONS.join(",")}
            className="sr-only"
            aria-label="Choose files to upload"
            onChange={(event) => {
              add(event.target.files);
              event.target.value = "";
            }}
          />
        </div>
      </div>

      {files.length > 0 && (
        <div className={`${card} space-y-4 p-4`}>
          <ul className="space-y-2">
            {files.map((file, index) => {
              const rejected = rejectReason(file.name, file.size);
              return (
                <li
                  key={`${file.name}-${index}`}
                  className={`stagger flex items-center gap-3 rounded-xl border px-3 py-2 text-sm ${
                    rejected ? "border-warn/50 bg-warn-soft" : "border-brand-50 bg-brand-50/40"
                  }`}
                  style={{ "--i": index } as React.CSSProperties}
                >
                  <FileBadge name={file.name} />
                  <span className="min-w-0 flex-1 truncate font-medium">{file.name}</span>
                  <span className="flex items-center gap-1.5 text-neutral-600">
                    {rejected && <AlertIcon className="size-4 text-[#a86f00]" />}
                    {rejected ?? formatBytes(file.size)}
                  </span>
                  <button
                    type="button"
                    className="rounded-full p-1.5 text-neutral-400 transition hover:bg-bad-soft hover:text-bad"
                    onClick={() => setFiles(files.filter((_, other) => other !== index))}
                    disabled={sending !== null}
                    aria-label={`Remove ${file.name}`}
                  >
                    <CrossIcon />
                  </button>
                </li>
              );
            })}
          </ul>
          <button
            type="button"
            className={`${button} w-full`}
            onClick={submit}
            disabled={sending !== null || accepted.length === 0}
          >
            <UploadIcon />
            {sending === null
              ? `Upload ${accepted.length} ${accepted.length === 1 ? "file" : "files"}`
              : `Uploading ${sending}%`}
          </button>
        </div>
      )}

      {error && (
        <p
          role="alert"
          className="flex animate-pop items-center gap-2 rounded-xl border border-bad/30 bg-bad-soft px-4 py-3 text-sm"
        >
          <AlertIcon className="size-4 text-bad" />
          {error}
        </p>
      )}

      {batches.map((id) => (
        <BatchProgress key={id} batchId={id} />
      ))}
      {batches.length > 0 && (
        <p className={`${muted} text-center`}>
          <Link href="/documents" className={link}>
            See all documents
          </Link>
        </p>
      )}
    </div>
  );
}
