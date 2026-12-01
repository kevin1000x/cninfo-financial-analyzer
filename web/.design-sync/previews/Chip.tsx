import { Chip } from "@/components/ui";

/*
 * The five verdict tones are the load-bearing case (DESIGN.md § 结论核查):
 * NOT_COVERED / NOT_CHECKABLE are SUCCESSFUL outcomes and stay `neutral` —
 * red is reserved for INCONSISTENT, the finding the page exists to surface.
 */

export function VerdictTones() {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Chip tone="success">一致 3</Chip>
      <Chip tone="danger">不一致 1</Chip>
      <Chip tone="warn">口径未声明 0</Chip>
      <Chip tone="neutral">核不了 2</Chip>
      <Chip tone="neutral">不是可核声明 1</Chip>
    </div>
  );
}

export function StatusDots() {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Chip tone="accent" dot pulse>
        运行中
      </Chip>
      <Chip tone="success" dot>
        已完成
      </Chip>
      <Chip tone="neutral" dot>
        等待中
      </Chip>
      <Chip tone="danger" dot>
        失败
      </Chip>
    </div>
  );
}

export function FixtureWarning() {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Chip tone="warn">不是真实公司</Chip>
      <Chip tone="accent">年报</Chip>
    </div>
  );
}
