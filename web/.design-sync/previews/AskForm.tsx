import { useState } from "react";
import { AskForm } from "@/components/AskForm";

/*
 * AskForm is fully controlled (`value` + `onChange`), so each cell owns a bit
 * of state. All copy is a prop on purpose: the same box serves the batch
 * view's "问一个问题" and the audit view's "粘一段结论".
 */

export function Question() {
  const [v, setV] = useState("");
  return (
    <AskForm
      value={v}
      onChange={setV}
      onSubmit={() => {}}
      busy={false}
      maxBytes={2000}
    />
  );
}

export function ClaimCheck() {
  const [v, setV] = useState(
    "TEST-A 2023 年的资产负债率是 41.2%，同期经营活动现金流净额 18.4 亿元。",
  );
  return (
    <AskForm
      value={v}
      onChange={setV}
      onSubmit={() => {}}
      busy={false}
      maxBytes={2000}
      rows={3}
      label="粘一段结论"
      placeholder="把别人给你的那段结论粘进来，逐条判定…"
      submitLabel="逐条核"
      busyLabel="正在核…"
      emptyHint="先粘一段结论，再点逐条核。"
      hint="不带数就是提问 —— 核查是问答的超集"
    />
  );
}

export function Busy() {
  const [v, setV] = useState("DEMO-A 2023 年的资产负债率是多少？");
  return (
    <AskForm
      value={v}
      onChange={setV}
      onSubmit={() => {}}
      busy
      maxBytes={2000}
    />
  );
}

export function OverByteLimit() {
  const [v, setV] = useState(
    "TEST-A 2023 年的资产负债率是 41.2%，同期经营活动现金流净额 18.4 亿元，" +
      "研发费用率较上年提升 1.8 个百分点，存货周转天数下降至 96 天。",
  );
  return (
    <AskForm
      value={v}
      onChange={setV}
      onSubmit={() => {}}
      busy={false}
      maxBytes={120}
    />
  );
}
