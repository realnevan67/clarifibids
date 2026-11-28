import { ShieldAlert } from "lucide-react";

export interface IndexedManual {
  id: string;
  title: string;
  file_name: string;
  document_type: string;
  chunk_count: number;
  status: string;
  created_at: string | null;
}

interface ManualIndexPanelProps {
  documents: IndexedManual[];
  loading: boolean;
  onRefresh: () => void;
}

export function ManualIndexPanel({
  documents,
  loading,
  onRefresh,
}: ManualIndexPanelProps) {
  return (
    <main
      className="main-content"
      style={{ overflowY: "auto", background: "#f8fafc" }}
    >
      <div className="admin-panel-container">
        {/* Admin Header Card */}
        <div className="admin-header-card">
          <div>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: "0.5rem",
                marginBottom: "0.25rem",
              }}
            >
              <ShieldAlert size={20} color="#0284c7" />
              <span
                style={{
                  fontSize: "0.8rem",
                  color: "#0284c7",
                  fontWeight: 700,
                  textTransform: "uppercase",
                }}
              >
                Central Knowledge Base Administration
              </span>
            </div>
            <h2
              style={{ fontSize: "1.5rem", fontWeight: 700, color: "#0f172a" }}
            >
              Admin Control Panel
            </h2>
            <p style={{ fontSize: "0.85rem", color: "#64748b" }}>
              Review the eight manuals indexed as the app’s knowledge base.
            </p>
          </div>
        </div>

        {/* Quick Metrics */}
        <div className="admin-stats-grid">
          <div className="admin-stat-card">
            <div
              style={{ fontSize: "0.78rem", color: "#64748b", fontWeight: 600 }}
            >
              Total Knowledge Sources
            </div>
            <div
              style={{
                fontSize: "1.6rem",
                fontWeight: 700,
                color: "#0f172a",
                marginTop: "0.25rem",
              }}
            >
              {documents.length} Documents
            </div>
          </div>
          <div className="admin-stat-card">
            <div
              style={{ fontSize: "0.78rem", color: "#64748b", fontWeight: 600 }}
            >
              Total Indexed Chunks
            </div>
            <div
              style={{
                fontSize: "1.6rem",
                fontWeight: 700,
                color: "#0284c7",
                marginTop: "0.25rem",
              }}
            >
              {documents.reduce((acc, d) => acc + (d.chunk_count || 0), 0)}{" "}
              Chunks
            </div>
          </div>
          <div className="admin-stat-card">
            <div
              style={{ fontSize: "0.78rem", color: "#64748b", fontWeight: 600 }}
            >
              Embedding Dimension
            </div>
            <div
              style={{
                fontSize: "1.6rem",
                fontWeight: 700,
                color: "#16a34a",
                marginTop: "0.25rem",
              }}
            >
              384 dims (BAAI)
            </div>
          </div>
          <div className="admin-stat-card">
            <div
              style={{ fontSize: "0.78rem", color: "#64748b", fontWeight: 600 }}
            >
              Role RBAC Policies
            </div>
            <div
              style={{
                fontSize: "1.6rem",
                fontWeight: 700,
                color: "#9333ea",
                marginTop: "0.25rem",
              }}
            >
              3 roles + shared evidence
            </div>
          </div>
        </div>

        {/* Ingested Documents List */}
        <div className="admin-docs-table-card">
          <div
            style={{
              padding: "1.25rem 1.5rem",
              borderBottom: "1px solid #e2e8f0",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}
          >
            <h3
              style={{ fontSize: "1.05rem", fontWeight: 700, color: "#0f172a" }}
            >
              Ingested Knowledge Documents
            </h3>
            <button
              onClick={onRefresh}
              className="download-doc-btn"
              style={{ fontSize: "0.78rem" }}
            >
              Refresh List
            </button>
          </div>

          {loading ? (
            <div
              style={{ padding: "2rem", textAlign: "center", color: "#64748b" }}
            >
              Loading knowledge base records...
            </div>
          ) : documents.length === 0 ? (
            <div
              style={{ padding: "3rem", textAlign: "center", color: "#64748b" }}
            >
              No manuals are currently indexed.
            </div>
          ) : (
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Document Title</th>
                  <th>File Name</th>
                  <th>Format</th>
                  <th>Total Chunks</th>
                  <th>Indexing Status</th>
                  <th>Date Indexed</th>
                </tr>
              </thead>
              <tbody>
                {documents.map((doc) => (
                  <tr key={doc.id}>
                    <td style={{ fontWeight: 600, color: "#0f172a" }}>
                      {doc.title}
                    </td>
                    <td style={{ color: "#475569" }}>{doc.file_name}</td>
                    <td>
                      <span
                        style={{
                          fontSize: "0.72rem",
                          background: "#e2e8f0",
                          padding: "0.2rem 0.5rem",
                          borderRadius: "4px",
                          fontWeight: 700,
                        }}
                      >
                        {doc.document_type}
                      </span>
                    </td>
                    <td style={{ fontWeight: 700, color: "#0284c7" }}>
                      {doc.chunk_count} chunks
                    </td>
                    <td>
                      <span
                        style={{
                          fontSize: "0.72rem",
                          background:
                            doc.status === "INDEXED" ? "#dcfce7" : "#fef3c7",
                          color:
                            doc.status === "INDEXED" ? "#15803d" : "#b45309",
                          padding: "0.2rem 0.55rem",
                          borderRadius: "999px",
                          fontWeight: 700,
                        }}
                      >
                        {doc.status}
                      </span>
                    </td>
                    <td style={{ color: "#64748b", fontSize: "0.8rem" }}>
                      {doc.created_at
                        ? new Date(doc.created_at).toLocaleDateString()
                        : "N/A"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </main>
  );
}
