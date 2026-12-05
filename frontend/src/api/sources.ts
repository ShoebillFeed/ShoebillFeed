import client from "./client";
import type { Source, SourceCreate, SourceUpdate } from "../types/source";

export const sourcesApi = {
  list: () => client.get<Source[]>("/sources").then((r) => r.data),
  listShared: () => client.get<Source[]>("/sources/shared").then((r) => r.data),
  create: (data: SourceCreate) => client.post<Source>("/sources", data).then((r) => r.data),
  update: (id: string, data: SourceUpdate) =>
    client.patch<Source>(`/sources/${id}`, data).then((r) => r.data),
  delete: (id: string) => client.delete(`/sources/${id}`),
  fetch: (id: string) => client.post(`/sources/${id}/fetch`).then((r) => r.data),
  fetchAll: () => client.post("/sources/fetch-all").then((r) => r.data),
  export: () => client.get<SourceCreate[]>("/sources/export").then((r) => r.data),
  import: (data: SourceCreate[]) => client.post<Source[]>("/sources/import", data).then((r) => r.data),
  // OPML is the interchange format every other reader speaks. Lossy by
  // nature -- only rss/atom sources can be expressed -- so it sits beside
  // the JSON pair above rather than replacing it.
  exportOpml: () => client.get<string>("/sources/export.opml", { responseType: "text" }).then((r) => r.data),
  importOpml: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return client.post<Source[]>("/sources/import.opml", form).then((r) => r.data);
  },
  // Dry-runs a candidate config without saving it. A fetch that fails comes
  // back as 200 with ok=false, so only transport/auth errors throw here.
  test: (source_type: string, config: Record<string, string>) =>
    client
      .post<SourceTestResult>("/sources/test", { source_type, config }, { timeout: 120_000 })
      .then((r) => r.data),
  suggestScraperConfig: (url: string) =>
    client.post<ScraperSuggestion>("/sources/scraper/suggest", { url }, { timeout: 120_000 }).then((r) => r.data),
};

export interface SourceTestResult {
  ok: boolean;
  item_count: number;
  preview: { title: string; url: string; snippet: string; published_at: string | null }[];
  error: string | null;
}

export interface ScraperSuggestion {
  config: {
    url: string;
    item_selector: string;
    title_selector: string;
    link_selector: string;
    content_selector: string;
  };
  preview: { title: string; url: string; content: string }[];
  item_count: number;
}
