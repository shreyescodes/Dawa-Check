// All user-visible strings for the Phase 1 shell live here, so nothing is
// hard-coded in components. Phase 7 replaces this file with next-intl (en + hi).
export const copy = {
  title: "DawaCheck",
  tagline: "Neutral medicine-price information for patients in India.",
  skeletonNotice:
    "This is the Phase 1 skeleton. It proves the web app, the API and the database are wired together. There are no product features yet.",
  statusHeading: "System status",
  statusChecking: "Checking the API…",
  status: {
    ready: "API and database are ready.",
    "not-ready": "The API is running, but its database is not ready.",
    unreachable: "The API cannot be reached.",
  },
  disclaimer: "Informational only. Not medical advice.",
} as const;

export type ApiState = keyof typeof copy.status;
