import { Suspense } from "react";

import { ApiStatus } from "./api-status";
import { copy } from "./copy";

export default function Home() {
  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col gap-6 p-8">
      <header>
        <h1 className="text-3xl font-semibold">{copy.title}</h1>
        <p className="mt-2 text-lg">{copy.tagline}</p>
      </header>

      <p>{copy.skeletonNotice}</p>

      <section aria-labelledby="status-heading" className="rounded-lg border p-4">
        <h2 id="status-heading" className="text-xl font-medium">
          {copy.statusHeading}
        </h2>
        <Suspense fallback={<p role="status">{copy.statusChecking}</p>}>
          <ApiStatus />
        </Suspense>
      </section>

      <footer className="mt-auto text-sm">{copy.disclaimer}</footer>
    </main>
  );
}
