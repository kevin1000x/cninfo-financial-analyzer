/*
 * design-sync bundle entry. This repo is an app, not a published library:
 * package.json has no `exports`/`main`, and dist/ is a hashed app build, so the
 * converter has no dist entry to walk. This barrel is that entry - it names the
 * exact components the sync ships and nothing else.
 *
 * StreamView is deliberately absent: it opens an EventSource against the live
 * pipeline backend on mount, so it has no honest static render.
 */
export { Button, Chip, Logomark } from "../src/components/ui";
export { AskForm } from "../src/components/AskForm";
export { CoveragePanel } from "../src/components/CoveragePanel";
export { JobForm } from "../src/components/JobForm";
export { ResultCard } from "../src/components/ResultCard";
export { VerdictList } from "../src/components/VerdictList";
