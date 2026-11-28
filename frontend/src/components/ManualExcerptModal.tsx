import { AlertCircle, BookOpen, X } from "lucide-react";

export interface ManualExcerpt {
  fileName: string;
  pageNumber: number | null;
  totalPages: number | null;
  locator?: string;
  highlightClause: string;
  pageText: string;
  loading: boolean;
  error: string | null;
}

interface ManualExcerptModalProps {
  preview: ManualExcerpt;
  onClose: () => void;
}

export function ManualExcerptModal({
  preview,
  onClose,
}: ManualExcerptModalProps) {
  return (
    <div
      className="modal-overlay"
      style={{
        position: "fixed",
        top: 0,
        left: 0,
        right: 0,
        bottom: 0,
        backgroundColor: "rgba(15, 23, 42, 0.75)",
        backdropFilter: "blur(4px)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        zIndex: 9999,
        padding: "1.5rem",
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        className="modal-card"
        style={{
          maxWidth: "820px",
          width: "100%",
          maxHeight: "90vh",
          display: "flex",
          flexDirection: "column",
          backgroundColor: "#ffffff",
          borderRadius: "12px",
          boxShadow: "0 25px 50px -12px rgba(0, 0, 0, 0.35)",
          border: "1px solid #cbd5e1",
          padding: "1.5rem",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            borderBottom: "1px solid #e2e8f0",
            paddingBottom: "0.85rem",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: "0.75rem",
            }}
          >
            <div
              style={{
                background: "#0284c7",
                color: "#fff",
                borderRadius: "8px",
                padding: "0.5rem",
                display: "flex",
              }}
            >
              <BookOpen size={22} />
            </div>
            <div>
              <h3
                style={{
                  margin: 0,
                  fontSize: "1.1rem",
                  color: "#0a2540",
                  fontWeight: 700,
                }}
              >
                Manual excerpt
              </h3>
              <p
                style={{
                  margin: "0.2rem 0 0 0",
                  fontSize: "0.8rem",
                  color: "#64748b",
                }}
              >
                📄 {preview.fileName} •{" "}
                {preview.pageNumber
                  ? `Page ${preview.pageNumber} of ${preview.totalPages}`
                  : preview.locator}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            style={{
              background: "#f1f5f9",
              border: "1px solid #cbd5e1",
              borderRadius: "6px",
              cursor: "pointer",
              color: "#475569",
              padding: "0.4rem",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
            title="Close Preview"
          >
            <X size={18} />
          </button>
        </div>

        <div style={{ padding: "1rem 0", flex: 1, overflowY: "auto" }}>
          {preview.loading ? (
            <div
              style={{
                textAlign: "center",
                padding: "3.5rem 0",
                color: "#64748b",
              }}
            >
              <div
                className="spinner"
                style={{ margin: "0 auto 1rem auto" }}
              ></div>
              <p style={{ fontSize: "0.9rem", fontWeight: 600 }}>
                Extracting exact page contents from official document...
              </p>
            </div>
          ) : preview.error ? (
            <div
              style={{
                background: "#fef2f2",
                border: "1px solid #fecaca",
                padding: "1.25rem",
                borderRadius: "8px",
                color: "#991b1b",
              }}
            >
              <AlertCircle size={22} style={{ marginBottom: "0.5rem" }} />
              <p style={{ fontWeight: 700 }}>Failed to load document preview</p>
              <p style={{ fontSize: "0.85rem", marginTop: "0.35rem" }}>
                {preview.error}
              </p>
            </div>
          ) : (
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: "1rem",
              }}
            >
              {preview.highlightClause && (
                <div
                  style={{
                    background: "#f0fdf4",
                    border: "1px solid #86efac",
                    borderRadius: "8px",
                    padding: "0.85rem 1rem",
                  }}
                >
                  <span
                    style={{
                      fontSize: "0.72rem",
                      textTransform: "uppercase",
                      letterSpacing: "0.05em",
                      color: "#166534",
                      fontWeight: 800,
                    }}
                  >
                    Highlighted Query Clause
                  </span>
                  <h4
                    style={{
                      margin: "0.35rem 0 0 0",
                      color: "#14532d",
                      fontSize: "0.95rem",
                      fontWeight: 700,
                    }}
                  >
                    {preview.highlightClause}
                  </h4>
                </div>
              )}

              <div
                style={{
                  background: "#f8fafc",
                  border: "1px solid #e2e8f0",
                  borderRadius: "8px",
                  padding: "1.25rem",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    marginBottom: "0.75rem",
                    borderBottom: "1px solid #e2e8f0",
                    paddingBottom: "0.5rem",
                  }}
                >
                  <span
                    style={{
                      fontSize: "0.75rem",
                      fontWeight: 800,
                      color: "#334155",
                      textTransform: "uppercase",
                      letterSpacing: "0.04em",
                    }}
                  >
                    Document Page Extracted Content
                  </span>
                  <span
                    style={{
                      fontSize: "0.75rem",
                      color: "#0284c7",
                      fontWeight: 600,
                    }}
                  >
                    GePNIC Authoritative Source
                  </span>
                </div>
                <pre
                  style={{
                    whiteSpace: "pre-wrap",
                    wordBreak: "break-word",
                    fontFamily: "inherit",
                    fontSize: "0.88rem",
                    lineHeight: 1.65,
                    color: "#0f172a",
                    maxHeight: "380px",
                    overflowY: "auto",
                    margin: 0,
                  }}
                >
                  {preview.pageText}
                </pre>
              </div>
            </div>
          )}
        </div>

        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            borderTop: "1px solid #e2e8f0",
            paddingTop: "0.85rem",
            marginTop: "auto",
          }}
        >
          <span style={{ fontSize: "0.76rem", color: "#64748b" }}>
            National Informatics Centre (NIC) • eProcurement Project
          </span>
          <button
            type="button"
            className="submit-auth-btn"
            style={{
              width: "auto",
              padding: "0.5rem 1.4rem",
              fontSize: "0.88rem",
            }}
            onClick={onClose}
          >
            Close Preview
          </button>
        </div>
      </div>
    </div>
  );
}
