import { ResultCard } from "@/components/ResultCard";

/* These static examples use fictional job IDs and filenames. Capture clicks so preview buttons never request a download. */

export function Completed() {
  return (
    <div onClickCapture={(event) => event.stopPropagation()}>
      <ResultCard
        jobId="demo-completed"
        rows={42}
        resultPath="examples/demo-result.xlsx"
        onReset={() => {}}
      />
    </div>
  );
}

export function SingleObservation() {
  return (
    <div onClickCapture={(event) => event.stopPropagation()}>
      <ResultCard
        jobId="demo-single-row"
        rows={1}
        resultPath="examples/demo-single-row.xlsx"
        onReset={() => {}}
      />
    </div>
  );
}

export function NoResultFile() {
  return (
    <div onClickCapture={(event) => event.stopPropagation()}>
      <ResultCard
        jobId="demo-empty"
        rows={0}
        resultPath={null}
        onReset={() => {}}
      />
    </div>
  );
}
