export interface GraphHop {
  from: string;
  relationship: string;
  to: string;
}

interface Source {
  source: string;
  url?: string;
  source_type?: "web";
  file_name?: string;
  item_number?: number;
  page_number?: number | null;
  locator?: string;
  chunk_id?: string;
  audience_roles?: string[];
  question?: string;
  similarity_score?: number;
  content_snippet?: string;
  graph_path?: GraphHop[];
}

export interface ChatMessage {
  id: string;
  sender: "user" | "assistant";
  text: string;
  role?: string;
  classification?: {
    category: string;
    subcategory: string;
    intent: string;
    depth_level: string;
    confidence_score: number;
    entities: string[];
  };
  sources?: Source[];
  evaluation?: {
    is_relevant: boolean;
    is_sufficient: boolean;
    coverage_score: number;
    action: string;
    reason: string;
  };
  latency_ms?: number;
  strategy?: string;
  retrievedGraphPaths?: GraphHop[][];
}
