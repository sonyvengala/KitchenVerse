import React, { useEffect, useRef } from 'react';
import { Download, ExternalLink, FileText, X } from 'lucide-react';
import apiClient from '../../lib/api';

export interface PreviewDocumentState {
  objectUrl: string;
  filename: string;
  mimeType: string;
}

interface LicenseDocumentPreviewModalProps {
  doc: PreviewDocumentState | null;
  onClose: () => void;
}

export async function fetchAuthenticatedLicenseDocument(
  docId: string | number,
  fallbackFilename?: string
): Promise<PreviewDocumentState> {
  const res = await apiClient.fetchBlob(`/api/v1/kitchen/license/document/${docId}`, true);
  const objectUrl = URL.createObjectURL(res.blob);
  return {
    objectUrl,
    filename: res.filename || fallbackFilename || `license_document_${docId}`,
    mimeType: res.contentType || res.blob.type || 'application/octet-stream',
  };
}

export async function downloadAuthenticatedLicenseDocument(
  docId: string | number,
  fallbackFilename?: string
): Promise<void> {
  const doc = await fetchAuthenticatedLicenseDocument(docId, fallbackFilename);
  try {
    const link = document.createElement('a');
    link.href = doc.objectUrl;
    link.download = doc.filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    setTimeout(() => URL.revokeObjectURL(doc.objectUrl), 1500);
  }
}

export const LicenseDocumentPreviewModal: React.FC<LicenseDocumentPreviewModalProps> = ({
  doc,
  onClose,
}) => {
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (doc && !dialog.open) {
      dialog.showModal();
    } else if (!doc && dialog.open) {
      dialog.close();
    }
  }, [doc]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    const handleClose = () => {
      onClose();
    };
    dialog.addEventListener('close', handleClose);
    return () => {
      dialog.removeEventListener('close', handleClose);
    };
  }, [onClose]);

  const handleBackdropClick = (e: React.PointerEvent<HTMLDialogElement>) => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const rect = dialog.getBoundingClientRect();
    const outside =
      e.clientX < rect.left ||
      e.clientX > rect.right ||
      e.clientY < rect.top ||
      e.clientY > rect.bottom;
    if (outside) {
      dialog.close();
    }
  };

  const isPdf = doc?.mimeType?.toLowerCase().includes('pdf') || doc?.filename?.toLowerCase().endsWith('.pdf');
  const isImage = doc?.mimeType?.toLowerCase().startsWith('image/');

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="license-preview-title"
      onPointerDown={handleBackdropClick}
      className="m-auto w-full max-w-4xl rounded-2xl bg-white p-0 shadow-2xl border border-gray-200 overflow-hidden"
    >
      {doc && (
        <div className="flex flex-col max-h-[90vh]">
          <div className="flex items-center justify-between px-5 py-3.5 border-b border-gray-200 bg-gray-50">
            <div className="flex items-center gap-2.5 min-w-0">
              <FileText className="w-5 h-5 text-emerald-700 shrink-0" aria-hidden="true" />
              <div className="min-w-0">
                <h1 id="license-preview-title" className="text-sm font-bold text-gray-900 truncate">
                  {doc.filename}
                </h1>
                <p className="text-[11px] text-gray-500">{doc.mimeType}</p>
              </div>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              <a
                href={doc.objectUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-white border border-gray-200 hover:bg-gray-100 text-gray-800 rounded-lg text-xs font-semibold transition"
              >
                <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Open Tab</span>
              </a>
              <a
                href={doc.objectUrl}
                download={doc.filename}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-emerald-700 hover:bg-emerald-800 text-white rounded-lg text-xs font-semibold transition"
              >
                <Download className="w-3.5 h-3.5" aria-hidden="true" />
                <span>Download</span>
              </a>
              <button
                type="button"
                autoFocus
                onClick={() => dialogRef.current?.close()}
                aria-label="Close document preview"
                className="p-1.5 rounded-lg text-gray-500 hover:text-gray-800 hover:bg-gray-200 transition"
              >
                <X className="w-4 h-4" aria-hidden="true" />
              </button>
            </div>
          </div>

          <div className="flex-1 bg-slate-100 p-4 overflow-auto flex items-center justify-center min-h-[60vh]">
            {isPdf ? (
              <iframe
                title={`License document preview: ${doc.filename}`}
                src={doc.objectUrl}
                className="w-full h-[70vh] rounded-xl border border-gray-200 bg-white"
              />
            ) : isImage ? (
              <img
                src={doc.objectUrl}
                alt={`Uploaded FSSAI license document ${doc.filename}`}
                className="max-w-full max-h-[70vh] object-contain rounded-xl shadow-sm bg-white"
              />
            ) : (
              <div className="text-center space-y-3 p-8 bg-white rounded-xl border border-gray-200">
                <p className="text-sm font-semibold text-gray-800">
                  Preview unavailable for {doc.mimeType}
                </p>
                <a
                  href={doc.objectUrl}
                  download={doc.filename}
                  className="inline-flex items-center gap-1.5 px-4 py-2 bg-emerald-700 text-white rounded-xl text-xs font-bold"
                >
                  <Download className="w-4 h-4" />
                  <span>Download Document</span>
                </a>
              </div>
            )}
          </div>
        </div>
      )}
    </dialog>
  );
};
