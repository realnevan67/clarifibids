import { useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Network,
  Search,
  X,
} from "lucide-react";
import type { ChatMessage, GraphHop } from "../chatTypes";
import "./KnowledgeGraphModal.css";

export interface GraphNode {
  id: string;
  name: string;
  node_type: string;
  description?: string | null;
}

interface GraphEdge {
  source: string;
  target: string;
  relationship_type: string;
}

export interface GraphData {
  total_nodes?: number;
  total_edges?: number;
  nodes: GraphNode[];
  edges: GraphEdge[];
}

const NODE_LABELS: Record<string, string> = {
  ROLE: "Role",
  TOPIC: "Topic",
  ISSUE: "Issue",
  PROCEDURE: "Procedure",
  CONDITION: "Condition",
  RULE: "Rule",
  DOCUMENT: "Manual",
  CHUNK: "Excerpt",
};

const RELATION_LABELS: Record<string, string> = {
  MAY_ACCESS: "May access",
  PRECEDES: "Precedes",
  REQUIRES: "Requires",
  GOVERNED_BY: "Governed by",
  ENABLES: "Enables",
  ADDRESSED_BY: "Addressed by",
  MAY_RESULT_IN: "May result in",
  CONTAINS: "Contains",
  SUPPORTED_BY: "Supported by",
  NEXT_CHUNK: "Next excerpt",
  OCCURS_DURING: "Occurs during",
  HAS_RECOMMENDATION: "Has recommendation",
};

function nodeLabel(node: GraphNode) {
  return NODE_LABELS[node.node_type] ?? node.node_type;
}

interface Connection {
  node: GraphNode;
  relationship: string;
}

function ConnectionList({
  direction,
  connections,
  onSelect,
}: {
  direction: "incoming" | "outgoing";
  connections: Connection[];
  onSelect: (node: GraphNode) => void;
}) {
  const pageSize = 5;
  const [page, setPage] = useState(0);
  const offset = page * pageSize;
  const last = Math.min(offset + pageSize, connections.length);

  return (
    <section className={`kg-connections kg-connections--${direction}`}>
      <h3>
        {direction === "incoming" ? "Incoming" : "Outgoing"}
        <span>{connections.length}</span>
      </h3>
      {connections.length === 0 ? (
        <p className="kg-empty">No {direction} relationships.</p>
      ) : (
        <ul className="kg-branches">
          {connections.slice(offset, last).map(({ node, relationship }) => (
            <li key={`${node.id}:${relationship}`}>
              <button type="button" onClick={() => onSelect(node)}>
                <span className="kg-edge">
                  {direction === "incoming" && (
                    <ArrowRight aria-hidden="true" size={13} />
                  )}
                  {RELATION_LABELS[relationship] ?? relationship}
                  {direction === "outgoing" && (
                    <ArrowRight aria-hidden="true" size={13} />
                  )}
                </span>
                <strong>{node.name}</strong>
                <span className="kg-node-type">{nodeLabel(node)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {connections.length > pageSize && (
        <div
          className="kg-pagination"
          aria-label={`${direction} relationship pages`}
        >
          <span>
            {offset + 1}–{last} of {connections.length}
          </span>
          <button
            type="button"
            aria-label={`Previous ${direction} relationships`}
            disabled={page === 0}
            onClick={() => setPage(page - 1)}
          >
            <ChevronLeft size={16} aria-hidden="true" />
          </button>
          <button
            type="button"
            aria-label={`Next ${direction} relationships`}
            disabled={last === connections.length}
            onClick={() => setPage(page + 1)}
          >
            <ChevronRight size={16} aria-hidden="true" />
          </button>
        </div>
      )}
    </section>
  );
}

interface QueryEvidence {
  question: string;
  answer: ChatMessage;
}

function GraphHops({ hops }: { hops: GraphHop[] }) {
  return (
    <ol className="kg-query-hops">
      {hops.map((hop, index) => (
        <li key={index}>
          <strong>{hop.from}</strong>
          <span className="kg-edge">
            {RELATION_LABELS[hop.relationship] ??
              hop.relationship.replaceAll("_", " ").toLowerCase()}
            <ArrowRight size={15} aria-hidden="true" />
          </span>
          <strong>{hop.to}</strong>
        </li>
      ))}
    </ol>
  );
}

function QueryPath({ evidence }: { evidence: QueryEvidence }) {
  const cited = (evidence.answer.sources ?? []).flatMap((source, index) =>
    source.graph_path?.length
      ? [{ source, index, hops: source.graph_path }]
      : [],
  );
  const citedKeys = new Set(cited.map(({ hops }) => JSON.stringify(hops)));
  const others = new Map<string, GraphHop[]>();
  for (const hops of evidence.answer.retrievedGraphPaths ?? []) {
    const key = JSON.stringify(hops);
    if (!citedKeys.has(key)) others.set(key, hops);
  }

  return (
    <section className="kg-query" aria-label="Latest query path">
      <div className="kg-query-heading">
        <span>Latest question</span>
        <h3>{evidence.question}</h3>
        {evidence.answer.strategy && (
          <p>Retrieval strategy: {evidence.answer.strategy}</p>
        )}
      </div>
      {cited.map(({ source, index, hops }) => (
        <article className="kg-query-source" key={index}>
          <h4>
            [{index + 1}] {source.file_name ?? source.source}
          </h4>
          {source.locator && <p>{source.locator}</p>}
          <GraphHops hops={hops} />
        </article>
      ))}
      {[...others].map(([key, hops]) => (
        <article className="kg-query-source" key={key}>
          <h4>Retrieved path · No citation</h4>
          <GraphHops hops={hops} />
        </article>
      ))}
      {cited.length === 0 && others.size === 0 && (
        <p className="kg-query-empty">
          {evidence.answer.strategy === "VECTOR_RAG"
            ? "This answer used vector search. There is no graph traversal path to display."
            : "No graph traversal path was recorded for this answer. For an older answer, run the question again."}
        </p>
      )}
    </section>
  );
}

interface KnowledgeGraphModalProps {
  queryEvidence?: QueryEvidence;
  graphData: GraphData | null;
  loadingGraph: boolean;
  selectedGraphNode: GraphNode | null;
  setSelectedGraphNode: (node: GraphNode) => void;
  onClose: () => void;
}

export function KnowledgeGraphModal({
  queryEvidence,
  graphData,
  loadingGraph,
  selectedGraphNode,
  setSelectedGraphNode,
  onClose,
}: KnowledgeGraphModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const focusRef = useRef<HTMLHeadingElement>(null);
  const [showBrowse, setShowBrowse] = useState(false);
  const [search, setSearch] = useState("");
  const [type, setType] = useState("");
  const [history, setHistory] = useState<GraphNode[]>([]);

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);

  const nodesById = useMemo(
    () => new Map(graphData?.nodes.map((node) => [node.id, node])),
    [graphData],
  );
  const types = useMemo(
    () => [...new Set(graphData?.nodes.map((node) => node.node_type))].sort(),
    [graphData],
  );
  const matchingNodes = useMemo(() => {
    const query = search.trim().toLowerCase();
    return (graphData?.nodes ?? [])
      .filter(
        (node) =>
          (!type || node.node_type === type) &&
          node.name.toLowerCase().includes(query),
      )
      .sort(
        (a, b) =>
          nodeLabel(a).localeCompare(nodeLabel(b)) ||
          a.name.localeCompare(b.name),
      );
  }, [graphData, search, type]);

  const incoming: Connection[] = [];
  const outgoing: Connection[] = [];
  for (const edge of graphData?.edges ?? []) {
    if (edge.target === selectedGraphNode?.id) {
      const node = nodesById.get(edge.source);
      if (node) incoming.push({ node, relationship: edge.relationship_type });
    }
    if (edge.source === selectedGraphNode?.id) {
      const node = nodesById.get(edge.target);
      if (node) outgoing.push({ node, relationship: edge.relationship_type });
    }
  }
  const sortConnections = (a: Connection, b: Connection) =>
    a.relationship.localeCompare(b.relationship) ||
    a.node.name.localeCompare(b.node.name);
  incoming.sort(sortConnections);
  outgoing.sort(sortConnections);

  function selectNode(node: GraphNode) {
    if (selectedGraphNode?.id === node.id) return;
    if (selectedGraphNode)
      setHistory((previous) => [...previous, selectedGraphNode]);
    setSelectedGraphNode(node);
    focusRef.current?.focus({ preventScroll: true });
  }

  function goBack() {
    const previous = history.at(-1);
    if (!previous) return;
    setHistory(history.slice(0, -1));
    setSelectedGraphNode(previous);
    focusRef.current?.focus({ preventScroll: true });
  }

  return (
    <dialog
      ref={dialogRef}
      className="kg-dialog"
      aria-labelledby="kg-title"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <div className="kg-shell">
        <header className="kg-header">
          <div className="kg-brand">
            <div className="kg-mark">
              <Network size={22} aria-hidden="true" />
            </div>
            <div>
              <h2 id="kg-title">Knowledge graph</h2>
              <p>
                {graphData
                  ? `${graphData.nodes.length.toLocaleString()} nodes · ${graphData.edges.length.toLocaleString()} relationships`
                  : "Manual evidence"}
              </p>
            </div>
          </div>
          <button
            type="button"
            className="kg-close"
            aria-label="Close graph"
            onClick={onClose}
          >
            <X size={22} aria-hidden="true" />
          </button>
        </header>

        {queryEvidence && (
          <nav className="kg-view-switch" aria-label="Knowledge graph views">
            <button
              type="button"
              aria-pressed={!showBrowse}
              onClick={() => setShowBrowse(false)}
            >
              Query path
            </button>
            <button
              type="button"
              aria-pressed={showBrowse}
              onClick={() => setShowBrowse(true)}
            >
              Browse graph
            </button>
          </nav>
        )}

        {queryEvidence && !showBrowse ? (
          <QueryPath evidence={queryEvidence} />
        ) : loadingGraph ? (
          <p className="kg-status" role="status">
            Loading the knowledge graph…
          </p>
        ) : !graphData ? (
          <p className="kg-status" role="alert">
            The graph could not load. Close it and try again.
          </p>
        ) : graphData.nodes.length === 0 ? (
          <p className="kg-status">
            There are no nodes available for this account.
          </p>
        ) : (
          <div className="kg-body">
            <aside className="kg-directory" aria-label="Node directory">
              <div className="kg-directory-controls">
                <h3>Browse nodes</h3>
                <label className="kg-search">
                  <Search size={17} aria-hidden="true" />
                  <input
                    type="search"
                    aria-label="Search nodes"
                    placeholder="Search by name"
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                  />
                </label>
                <select
                  aria-label="Node type"
                  value={type}
                  onChange={(event) => setType(event.target.value)}
                >
                  <option value="">All node types</option>
                  {types.map((kind) => (
                    <option key={kind} value={kind}>
                      {NODE_LABELS[kind] ?? kind}
                    </option>
                  ))}
                </select>
                <p className="kg-result-count" aria-live="polite">
                  {matchingNodes.length}{" "}
                  {matchingNodes.length === 1 ? "node" : "nodes"}
                </p>
              </div>
              <ul className="kg-node-list">
                {matchingNodes.map((node) => (
                  <li key={node.id}>
                    <button
                      type="button"
                      aria-pressed={node.id === selectedGraphNode?.id}
                      onClick={() => selectNode(node)}
                    >
                      <span className="kg-node-type">{nodeLabel(node)}</span>
                      <strong>{node.name}</strong>
                    </button>
                  </li>
                ))}
              </ul>
              {matchingNodes.length === 0 && (
                <p className="kg-empty kg-directory-empty">
                  No nodes match your filters.
                </p>
              )}
            </aside>

            <main className="kg-workspace">
              <div className="kg-toolbar">
                <p>Relationships</p>
                <button
                  type="button"
                  disabled={history.length === 0}
                  onClick={goBack}
                >
                  <ArrowLeft size={16} aria-hidden="true" /> Back
                </button>
              </div>
              {selectedGraphNode && (
                <div className="kg-map">
                  <article className="kg-focus">
                    <span className="kg-focus-type">
                      {nodeLabel(selectedGraphNode)}
                    </span>
                    <h3 tabIndex={-1} ref={focusRef}>
                      {selectedGraphNode.name}
                    </h3>
                    {selectedGraphNode.description && (
                      <p>{selectedGraphNode.description}</p>
                    )}
                  </article>
                  <ConnectionList
                    key={`${selectedGraphNode.id}-in`}
                    direction="incoming"
                    connections={incoming}
                    onSelect={selectNode}
                  />
                  <ConnectionList
                    key={`${selectedGraphNode.id}-out`}
                    direction="outgoing"
                    connections={outgoing}
                    onSelect={selectNode}
                  />
                </div>
              )}
            </main>
          </div>
        )}
      </div>
    </dialog>
  );
}
