import { Button } from "@/components/ui";

/* Labels are the app's own: 提问 / 新任务 / 取消 are the buttons that actually exist. */

export function Variants() {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="primary">提问</Button>
      <Button variant="secondary">新任务</Button>
      <Button variant="ghost">取消</Button>
      <Button variant="danger-ghost">清空</Button>
    </div>
  );
}

export function Sizes() {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="primary" size="md">
        下载 xlsx
      </Button>
      <Button variant="secondary" size="md">
        新任务
      </Button>
      <Button variant="secondary" size="sm">
        复制
      </Button>
      <Button variant="ghost" size="sm">
        取消
      </Button>
    </div>
  );
}

export function Disabled() {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="primary" disabled>
        正在算…
      </Button>
      <Button variant="secondary" disabled>
        下载 xlsx
      </Button>
    </div>
  );
}
