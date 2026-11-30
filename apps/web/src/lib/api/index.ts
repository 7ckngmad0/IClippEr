import { httpClient, type ApiClient } from "./client";
import { demoClient } from "./demo";

export * from "./types";
export type { ApiClient, ClipPatch } from "./client";

/** "demo" (Phase 1 default) uses local sample data; "live" calls the FastAPI backend. */
export const API_MODE = process.env.NEXT_PUBLIC_API_MODE === "live" ? "live" : "demo";

export const api: ApiClient = API_MODE === "live" ? httpClient : demoClient;

/** How far trims may extend beyond the AI-chosen boundaries, in seconds. */
export const TRIM_PAD = 10;
