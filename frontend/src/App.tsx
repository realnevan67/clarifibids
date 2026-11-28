import React, { useState, useRef, useCallback } from "react";
import { ShieldCheck, Send, BookOpen, LogOut, Trash2 } from "lucide-react";
import {
  KnowledgeGraphModal,
  type GraphData,
  type GraphNode,
} from "./components/KnowledgeGraphModal";

import { SignInPage } from "./components/SignInPage";
import { PortalBanner } from "./components/PortalBanner";
import {
  ManualIndexPanel,
  type IndexedManual,
} from "./components/ManualIndexPanel";

import { ChatMessageRow } from "./components/ChatMessageRow";
import {
  ManualExcerptModal,
  type ManualExcerpt,
} from "./components/ManualExcerptModal";
import type { ChatMessage } from "./chatTypes";

const API_ORIGIN = import.meta.env.VITE_API_ORIGIN ?? "http://localhost:8000";

const ROLE_QUERIES: Record<string, string[]> = {
  Bidder: [
    "What are the prerequisites, conditions, and relationship steps for bid submission lifecycle and DSC token configuration?",
    "What are the requirements of the client machine to access the e-Procurement site ?",
    "What is the default Date and Time format used in the System ?",
    "Can I access my eProcurement Account from a different client system ?",
    "What is the validity period of a Digital Signature Certificate ?",
  ],
  "Foreign Bidder": [
    "Can a foreign bidder or consultant get DSC from their respective country ?",
    "Can international consultant get DSC online without physical presence in India ?",
    "Whether Can I Upload BoQ with Currencies other than Indian Rupees ?",
    "Can International firm upload proposals on e-procurement portal with DSC ?",
  ],
  "Department User": [
    "Explain the multi-hop relationship and required quorum between Bid Opener Decryption Failure and Multi-party Bid Decryption Procedure",
    "What is the best practice in renewal of DSC pertaining to Department User ?",
    "What to do if Bid Opener name is not visible in bid openers list during tender creation ?",
    "Who can assign or deassign the role of bid opener and what is the procedure ?",
  ],
};

export default function App() {
  const [currentUser, setCurrentUser] = useState<{
    id: string;
    username: string;
    email: string;
    role: string;
  } | null>(null);
  const [authToken, setAuthToken] = useState<string | null>(() =>
    sessionStorage.getItem("clarifibids_token_v2"),
  );

  // Auth Form State
  const [creatingAccount, setCreatingAccount] = useState(false);
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [authError, setAuthError] = useState("");
  const [authSubmitting, setAuthSubmitting] = useState(false);

  const [queryText, setQueryText] = useState("");
  const [loading, setLoading] = useState(false);

  // Admin Knowledge Upload & Documents List State
  const [adminDocs, setAdminDocs] = useState<IndexedManual[]>([]);
  const [loadingDocs, setLoadingDocs] = useState(false);
  // Interactive Document Page Preview State
  const graphTriggerRef = useRef<HTMLButtonElement>(null);
  const [showGraphModal, setShowGraphModal] = useState(false);
  const [graphData, setGraphData] = useState<GraphData | null>(null);
  const [loadingGraph, setLoadingGraph] = useState(false);
  const [selectedGraphNode, setSelectedGraphNode] = useState<GraphNode | null>(
    null,
  );

  const fetchGraphData = async () => {
    setLoadingGraph(true);
    setShowGraphModal(true);
    try {
      const res = await fetch(`${API_ORIGIN}/api/v1/graph/visualize`, {
        headers: { Authorization: `Bearer ${authToken}` },
      });
      if (!res.ok) throw new Error(`Graph request failed (HTTP ${res.status})`);
      const data: GraphData = await res.json();
      setGraphData(data);
      const roleNode = data.nodes.find(
        (node) => node.node_type === "ROLE" && node.name === currentUser?.role,
      );
      setSelectedGraphNode(roleNode ?? data.nodes[0] ?? null);
    } catch (error) {
      setGraphData(null);
      setSelectedGraphNode(null);
      console.error("Failed to load graph data", error);
    } finally {
      setLoadingGraph(false);
    }
  };

  const [previewModal, setPreviewModal] = useState<
    ManualExcerpt & { isOpen: boolean }
  >({
    isOpen: false,
    fileName: "",
    pageNumber: 1,
    totalPages: 1,
    highlightClause: "",
    pageText: "",
    loading: false,
    error: null,
  });

  const openDocumentPreview = async (
    fileName: string,
    pageNumber: number | null = null,
    itemNumber?: number,
    chunkId?: string,
  ) => {
    setPreviewModal({
      isOpen: true,
      fileName,
      pageNumber,
      totalPages: 1,
      highlightClause: "",
      pageText: "",
      loading: true,
      error: null,
    });

    try {
      let url = `${API_ORIGIN}/api/v1/documents/preview?file_name=${encodeURIComponent(fileName)}`;
      if (pageNumber !== null) url += `&page_number=${pageNumber}`;
      if (chunkId) url += `&chunk_id=${encodeURIComponent(chunkId)}`;
      if (itemNumber !== undefined && itemNumber !== null) {
        url += `&item_number=${itemNumber}`;
      }
      const res = await fetch(url, {
        headers: { Authorization: `Bearer ${authToken}` },
      });
      if (!res.ok) {
        throw new Error(`Failed to load document preview (HTTP ${res.status})`);
      }
      const data = await res.json();
      setPreviewModal({
        isOpen: true,
        fileName: data.file_name,
        pageNumber: data.page_number,
        totalPages: data.total_pages,
        locator: data.locator,
        highlightClause: data.highlight_clause || "",
        pageText: data.page_text || "",
        loading: false,
        error: null,
      });
    } catch (err) {
      setPreviewModal((prev) => ({
        ...prev,
        loading: false,
        error: err instanceof Error ? err.message : "Error loading preview",
      }));
    }
  };

  const fetchAdminDocs = useCallback(async () => {
    const token = authToken || sessionStorage.getItem("clarifibids_token_v2");
    if (!token) return;
    setLoadingDocs(true);
    try {
      const res = await fetch(`${API_ORIGIN}/api/v1/admin/documents`, {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });
      if (res.ok) {
        const data = await res.json();
        setAdminDocs(data.documents || []);
      }
    } catch (e) {
      console.error("Failed to load documents", e);
    } finally {
      setLoadingDocs(false);
    }
  }, [authToken]);

  React.useEffect(() => {
    if (currentUser?.role === "ADMIN") {
      const pending = setTimeout(() => {
        void fetchAdminDocs();
      }, 0);
      return () => clearTimeout(pending);
    }
  }, [currentUser?.role, fetchAdminDocs]);

  const [messages, setMessages] = useState<ChatMessage[]>([]);

  const loadAccount = useCallback((user: NonNullable<typeof currentUser>) => {
    try {
      const saved = sessionStorage.getItem(
        `clarifibids_thread_${user.id}_${user.role}`,
      );
      setMessages(saved ? JSON.parse(saved) : []);
    } catch {
      setMessages([]);
    }
    setCurrentUser(user);
  }, []);

  React.useEffect(() => {
    if (!authToken) return;
    const controller = new AbortController();
    fetch(`${API_ORIGIN}/api/v1/auth/me`, {
      headers: { Authorization: `Bearer ${authToken}` },
      signal: controller.signal,
    })
      .then(async (response) => {
        if (controller.signal.aborted) return;
        if (response.ok) {
          const user = await response.json();
          if (!controller.signal.aborted) loadAccount(user);
        } else if (response.status === 401 || response.status === 403) {
          sessionStorage.removeItem("clarifibids_token_v2");
          setAuthToken(null);
          setCurrentUser(null);
          setMessages([]);
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted)
          console.error("Could not restore account session", error);
      });
    return () => controller.abort();
  }, [authToken, loadAccount]);

  React.useEffect(() => {
    if (currentUser) {
      sessionStorage.setItem(
        `clarifibids_thread_${currentUser.id}_${currentUser.role}`,
        JSON.stringify(messages),
      );
    }
  }, [messages, currentUser]);

  const handleLogout = async () => {
    try {
      if (authToken) {
        const result = await fetch(API_ORIGIN + "/api/v1/auth/logout", {
          method: "POST",
          headers: { Authorization: "Bearer " + authToken },
        });
        if (!result.ok && result.status !== 401)
          throw new Error("Logout failed");
      }
    } catch {
      setAuthError("Could not sign out. Try again.");
      return;
    }
    sessionStorage.removeItem("clarifibids_token_v2");
    if (currentUser)
      sessionStorage.removeItem(
        `clarifibids_thread_${currentUser.id}_${currentUser.role}`,
      );
    setCurrentUser(null);
    setAuthToken(null);
    setMessages([]);
  };

  const handleClearChat = () => {
    if (currentUser?.id) {
      sessionStorage.removeItem(
        `clarifibids_thread_${currentUser.id}_${currentUser.role}`,
      );
    }
    setMessages([]);
  };

  const handleLogin = async (event: React.FormEvent) => {
    event.preventDefault();
    setAuthError("");
    setAuthSubmitting(true);
    try {
      const res = await fetch(
        `${API_ORIGIN}/api/v1/auth/${creatingAccount ? "register" : "login"}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(
            creatingAccount
              ? { username, email, password }
              : { username, password },
          ),
        },
      );

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(
          typeof err.detail === "string"
            ? err.detail
            : "Check the account fields and try again.",
        );
      }

      const data = await res.json();
      sessionStorage.setItem("clarifibids_token_v2", data.access_token);
      setAuthToken(data.access_token);

      loadAccount(data.user);
      setPassword("");
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setAuthSubmitting(false);
    }
  };

  const handleSend = async (textToSend?: string) => {
    const q = textToSend || queryText;
    if (!q.trim() || loading || !currentUser) return;

    const lockedRole = currentUser.role;
    const userMsgId = crypto.randomUUID();
    const newMsg: ChatMessage = {
      id: userMsgId,
      sender: "user",
      text: q,
      role: lockedRole,
    };

    setMessages((prev) => [...prev, newMsg]);
    if (!textToSend) setQueryText("");
    setLoading(true);

    try {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
      };
      if (authToken) {
        headers["Authorization"] = `Bearer ${authToken}`;
      }

      const res = await fetch(`${API_ORIGIN}/api/v1/chat/query`, {
        method: "POST",
        headers,
        body: JSON.stringify({
          query_text: q,
          session_id: currentUser.id,
        }),
      });

      if (res.status === 401) {
        handleLogout();
        setAuthError("Your session expired. Sign in again.");
        return;
      }
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(
          errData.detail || `Server responded with status ${res.status}`,
        );
      }

      const data = await res.json();

      // Clean up raw markdown source references from text body since we have dedicated official cards
      let cleanedAnswer = (data.answer || "")
        .replace(/\*\*Source Attribution\*\*:[^\n]+/gi, "")
        .replace(/\*\*Source Reference\*\*:[^\n]+/gi, "")
        .replace(/\*+\s*GePNIC FAQ Repository, Item #[0-9]+/gi, "")
        .trim();

      const assistantMsg: ChatMessage = {
        id: crypto.randomUUID(),
        sender: "assistant",
        text: cleanedAnswer,
        classification: data.classification,
        sources: data.sources,
        evaluation: data.evaluation,
        latency_ms: data.latency_ms,
        strategy: data.strategy,
        retrievedGraphPaths: data.retrieved_graph_paths,
      };

      setMessages((prev) => [...prev, assistantMsg]);
    } catch (err) {
      const errorMsg: ChatMessage = {
        id: crypto.randomUUID(),
        sender: "assistant",
        text: `Error connecting to backend: ${err instanceof Error ? err.message : "Request failed"}. Please ensure the FastAPI backend is running on ${API_ORIGIN}.`,
      };
      setMessages((prev) => [...prev, errorMsg]);
    } finally {
      setLoading(false);
    }
  };

  const latestAnswer = messages.at(-1);
  const latestQuestion = messages.at(-2);
  const queryEvidence =
    latestAnswer?.sender === "assistant" && latestQuestion?.sender === "user"
      ? { question: latestQuestion.text, answer: latestAnswer }
      : undefined;

  if (!currentUser) {
    return (
      <SignInPage
        creatingAccount={creatingAccount}
        username={username}
        email={email}
        password={password}
        authError={authError}
        authSubmitting={authSubmitting}
        setUsername={setUsername}
        setEmail={setEmail}
        setPassword={setPassword}
        handleLogin={handleLogin}
        toggleAccountMode={() => {
          setCreatingAccount(!creatingAccount);
          setAuthError("");
        }}
      />
    );
  }

  return (
    <div className="clarifibids-container">
      <PortalBanner
        subtitle={`IST: ${new Date().toLocaleTimeString("en-IN", {
          timeZone: "Asia/Kolkata",
          hour: "2-digit",
          minute: "2-digit",
        })} (GMT+5:30)`}
      />

      <header className="header">
        <div className="header-left">
          <div
            className="logo-badge"
            style={{ background: "#0a2540", border: "2px solid #ff9933" }}
          >
            <ShieldCheck className="icon-shield" color="#ff9933" />
          </div>
          <div>
            <div
              style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}
            >
              <h1 className="title" style={{ color: "#0a2540" }}>
                CLARIFIBIDS
              </h1>
              <span
                style={{
                  fontSize: "0.68rem",
                  background: "#e0f2fe",
                  color: "#0369a1",
                  padding: "0.15rem 0.45rem",
                  borderRadius: "4px",
                  fontWeight: 700,
                  border: "1px solid #bae6fd",
                }}
              >
                GePNIC G2B ASSIST
              </span>
            </div>
            <p className="subtitle">
              Official Intelligence & Procedural Clarification Layer for
              eProcurement
            </p>
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "1rem" }}>
          <div
            className="role-selector-box"
            style={{ background: "#f8fafc", padding: "0.45rem 0.9rem" }}
          >
            <span className="role-label" style={{ color: "#475569" }}>
              Authorized Scope:
            </span>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: "0.4rem",
                fontWeight: 700,
                color: "var(--primary)",
                fontSize: "0.85rem",
              }}
            >
              <ShieldCheck size={16} color="#0284c7" />
              <span>{currentUser?.role || "Bidder"}</span>
            </div>
          </div>

          {/* View Knowledge Graph Button */}
          <button
            ref={graphTriggerRef}
            onClick={fetchGraphData}
            className="download-doc-btn"
            style={{
              background: "#f0fdf4",
              borderColor: "#86efac",
              color: "#166534",
              fontWeight: 700,
            }}
            title="Inspect manual topics and excerpt relationships"
          >
            <BookOpen size={15} color="#166534" />
            <span>Knowledge Graph</span>
          </button>

          {/* New / Reset Conversation Button */}
          {messages.length > 0 && (
            <button
              onClick={handleClearChat}
              className="download-doc-btn"
              style={{
                background: "#fef2f2",
                borderColor: "#fecaca",
                color: "#b91c1c",
              }}
              title="Clear current session chat history"
            >
              <Trash2 size={15} color="#b91c1c" />
              <span>Clear Thread</span>
            </button>
          )}

          {/* User Auth Profile & Sign Out */}
          <div className="user-auth-section">
            {currentUser && (
              <div className="user-profile-badge">
                <div className="user-avatar">
                  {currentUser.username.charAt(0).toUpperCase()}
                </div>
                <div className="user-info">
                  <span className="user-name">{currentUser.username}</span>
                  <span className="user-role-sub">{currentUser.email}</span>
                </div>
                <button
                  className="logout-icon-btn"
                  onClick={handleLogout}
                  title="Sign Out"
                >
                  <LogOut size={16} />
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      {/* Main Workspace (Admin Panel for ADMIN; Chat Interface for all other roles) */}
      {currentUser?.role === "ADMIN" ? (
        <ManualIndexPanel
          documents={adminDocs}
          loading={loadingDocs}
          onRefresh={fetchAdminDocs}
        />
      ) : (
        <>
          <main className="main-content">
            {/* Welcome Card if no messages */}

            {messages.length === 0 && (
              <div className="welcome-card">
                <div className="welcome-icon">
                  <ShieldCheck className="icon-book" color="#0284c7" />
                </div>
                <h2>GePNIC Procedural & Technical Helpdesk</h2>
                <p>
                  Ask any question about <strong>DSC token setup</strong>,{" "}
                  <strong>bid submission deadlines</strong>,{" "}
                  <strong>EMD fee payment & exemptions</strong>,{" "}
                  <strong>BoQ preparation</strong>, or{" "}
                  <strong>tender evaluation</strong>. ClarifiBids returns
                  excerpts from the indexed manuals with references you can
                  inspect.
                </p>
                <div className="example-prompts">
                  <p className="example-title">
                    Frequently Asked Questions for {currentUser?.role}:
                  </p>
                  <div className="pills-grid">
                    {(
                      ROLE_QUERIES[currentUser?.role || "Bidder"] ||
                      ROLE_QUERIES["Bidder"]
                    ).map((ex, i) => (
                      <button
                        key={i}
                        className="pill-btn"
                        onClick={() => handleSend(ex)}
                      >
                        {ex}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            )}

            {/* Message Feed */}
            <div className="message-feed">
              {messages.map((message) => (
                <ChatMessageRow
                  key={message.id}
                  message={message}
                  onOpenExcerpt={openDocumentPreview}
                />
              ))}
              {loading && (
                <div className="loading-indicator">
                  <div className="spinner"></div>
                  <span>
                    Classifying query and querying GePNIC Knowledge Base...
                  </span>
                </div>
              )}
            </div>
          </main>

          {/* Input Bar */}
          <footer className="footer-input">
            <form
              className="input-form"
              onSubmit={(e) => {
                e.preventDefault();
                handleSend();
              }}
            >
              <input
                type="text"
                className="chat-input"
                placeholder={`Ask a question as authorized ${currentUser?.role || "Bidder"}...`}
                value={queryText}
                onChange={(e) => setQueryText(e.target.value)}
                disabled={loading}
              />
              <button
                type="submit"
                className="send-btn"
                disabled={loading || !queryText.trim()}
              >
                <Send className="send-icon" />
              </button>
            </form>
            <p className="disclaimer">
              ClarifiBids is an intelligent assistance layer and does not modify
              GePNIC procurement workflows.
            </p>
          </footer>
        </>
      )}

      {/* Knowledge Graph Visual Flow Explorer Modal */}
      {showGraphModal && (
        <KnowledgeGraphModal
          queryEvidence={queryEvidence}
          graphData={graphData}
          loadingGraph={loadingGraph}
          selectedGraphNode={selectedGraphNode}
          setSelectedGraphNode={setSelectedGraphNode}
          onClose={() => {
            setShowGraphModal(false);
            requestAnimationFrame(() => graphTriggerRef.current?.focus());
          }}
        />
      )}

      {previewModal.isOpen && (
        <ManualExcerptModal
          preview={previewModal}
          onClose={() =>
            setPreviewModal((previous) => ({ ...previous, isOpen: false }))
          }
        />
      )}
    </div>
  );
}
