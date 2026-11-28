import { BookOpen, CheckCircle2 } from "lucide-react";
import type { ChatMessage } from "../chatTypes";

interface ChatMessageRowProps {
  message: ChatMessage;
  onOpenExcerpt: (
    filename: string,
    pageNumber: number | null,
    itemNumber?: number,
    chunkId?: string,
  ) => void;
}

export function ChatMessageRow({
  message,
  onOpenExcerpt,
}: ChatMessageRowProps) {
  return (
    <div className={`message-row ${message.sender}`}>
      <div className="message-bubble">
        {message.sender === "user" ? (
          <div className="user-message">
            <span className="user-role-tag">{message.role}</span>
            <p>{message.text}</p>
          </div>
        ) : (
          <div className="assistant-message">
            {message.strategy && (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "0.4rem",
                  marginBottom: "0.5rem",
                }}
              >
                <span
                  style={{
                    fontSize: "0.7rem",
                    fontWeight: 800,
                    textTransform: "uppercase",
                    padding: "0.2rem 0.55rem",
                    borderRadius: "4px",
                    background: message.strategy.includes("GRAPH")
                      ? "#f0fdf4"
                      : message.strategy.includes("WEB")
                        ? "#fff7ed"
                        : "#f0f9ff",
                    color: message.strategy.includes("GRAPH")
                      ? "#166534"
                      : message.strategy.includes("WEB")
                        ? "#c2410c"
                        : "#0369a1",
                    border: `1px solid ${message.strategy.includes("GRAPH") ? "#86efac" : message.strategy.includes("WEB") ? "#fed7aa" : "#bae6fd"}`,
                  }}
                >
                  ⚡ Active Routing: {message.strategy}
                </span>
              </div>
            )}
            <div className="response-text">
              {message.text.split("\n").map((line, idx) => (
                <p key={idx}>{line}</p>
              ))}
            </div>

            {/* Official Policy Citations Section */}
            {message.sources && message.sources.length > 0 ? (
              <div className="sources-container">
                <div className="official-source-banner">
                  <BookOpen size={16} color="#0284c7" />
                  <span
                    style={{
                      fontWeight: 700,
                      fontSize: "0.85rem",
                      color: "#0a2540",
                    }}
                  >
                    {message.sources.every(
                      (source) => source.source_type === "web",
                    )
                      ? "Web references"
                      : "Manual references"}
                  </span>
                  <div
                    style={{
                      marginLeft: "auto",
                      display: "flex",
                      alignItems: "center",
                      gap: "0.75rem",
                    }}
                  >
                    <span
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: "0.35rem",
                        fontSize: "0.75rem",
                        color: "#16a34a",
                        fontWeight: 600,
                      }}
                    >
                      <CheckCircle2 size={14} />{" "}
                      {message.sources.every(
                        (source) => source.source_type === "web",
                      )
                        ? "Public web sources"
                        : "Indexed manual"}
                    </span>
                  </div>
                </div>
                <div className="sources-list" style={{ marginTop: "0.6rem" }}>
                  {message.sources.map((s, idx) =>
                    s.source_type === "web" && s.url ? (
                      <div key={s.url} className="source-card">
                        <a
                          href={s.url}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          [{idx + 1}] {s.source}
                        </a>
                        <p>{s.content_snippet}</p>
                      </div>
                    ) : (
                      <div key={idx} className="source-card">
                        <div className="source-meta">
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: "0.5rem",
                              flexWrap: "wrap",
                            }}
                          >
                            <span
                              className="source-title"
                              style={{
                                fontWeight: 700,
                                color: "#0a2540",
                                fontSize: "0.82rem",
                              }}
                            >
                              [{idx + 1}] {s.file_name || "FAQ.docx"} (GePNIC
                              Procurement Manual)
                            </span>
                            {s.audience_roles?.length ? (
                              <span className="badge-item-number">
                                {s.audience_roles.includes("GENERAL")
                                  ? "All roles"
                                  : s.audience_roles.join(" · ")}
                              </span>
                            ) : null}
                            <span
                              className="badge-item-number"
                              style={{
                                background: "#f8fafc",
                                border: "1px solid #cbd5e1",
                                padding: "0.2rem 0.55rem",
                                borderRadius: "4px",
                                fontSize: "0.75rem",
                                fontWeight: 700,
                                color: "#1e293b",
                              }}
                            >
                              {s.page_number
                                ? "Excerpt"
                                : s.question
                                  ? "Entry"
                                  : "Excerpt"}{" "}
                              #{s.item_number}
                            </span>
                            <span
                              className="badge-page-reference cursor-pointer"
                              style={{
                                background: "#ecfdf5",
                                border: "1px solid #10b981",
                                padding: "0.25rem 0.75rem",
                                borderRadius: "4px",
                                fontSize: "0.75rem",
                                fontWeight: 800,
                                color: "#065f46",
                                cursor: "pointer",
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "0.35rem",
                                boxShadow: "0 1px 2px rgba(16, 185, 129, 0.15)",
                                transition: "all 0.2s ease",
                              }}
                            >
                              📖{" "}
                              {s.page_number
                                ? `Page ${s.page_number}`
                                : s.locator || "Document excerpt"}
                            </span>

                            <button
                              type="button"
                              style={{
                                background: "#f0f9ff",
                                border: "1px solid #bae6fd",
                                color: "#0284c7",
                                padding: "0.25rem 0.6rem",
                                borderRadius: "4px",
                                fontSize: "0.74rem",
                                fontWeight: 700,
                                cursor: "pointer",
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "0.25rem",
                              }}
                              title="Open quick text preview popup"
                              onClick={() =>
                                onOpenExcerpt(
                                  s.file_name || "FAQ.docx",
                                  s.page_number ?? null,
                                  s.item_number,
                                  s.chunk_id,
                                )
                              }
                            >
                              Quick Preview
                            </button>
                          </div>
                          <span className="similarity-badge">
                            Similarity:{" "}
                            {((s.similarity_score ?? 0) * 100).toFixed(0)}%
                          </span>
                        </div>
                        <p
                          className="source-q"
                          style={{
                            margin: "0.4rem 0 0.3rem 0",
                            color: "#1e3a8a",
                            fontWeight: 600,
                          }}
                        >
                          <strong>Official Clause:</strong> {s.question}
                        </p>
                        {!!s.graph_path?.length && (
                          <details
                            style={{
                              margin: "0.5rem 0",
                              fontSize: "0.8rem",
                            }}
                          >
                            <summary>Graph evidence path</summary>
                            <ol>
                              {s.graph_path.map((hop, index) => (
                                <li key={index}>
                                  {hop.from} →{" "}
                                  {hop.relationship
                                    .replaceAll("_", " ")
                                    .toLowerCase()}{" "}
                                  → {hop.to}
                                </li>
                              ))}
                            </ol>
                          </details>
                        )}
                        {s.content_snippet && (
                          <div
                            style={{
                              fontSize: "0.8rem",
                              color: "#334155",
                              background: "#f8fafc",
                              padding: "0.55rem 0.8rem",
                              borderRadius: "4px",
                              borderLeft: "3px solid #0284c7",
                              margin: "0.3rem 0 0 0",
                              lineHeight: 1.45,
                            }}
                          >
                            <strong style={{ color: "#0369a1" }}>
                              Excerpt from Manual:
                            </strong>{" "}
                            "{s.content_snippet}..."
                          </div>
                        )}
                      </div>
                    ),
                  )}
                </div>
              </div>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}
