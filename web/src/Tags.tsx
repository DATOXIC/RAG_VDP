import { isActive, type ApplicationRow, type Status } from "./api";
import { DECISION, STATUS } from "./format";
import { Icon, type IconName } from "./icons";

const TONE: Record<Status, IconName> = {
  draft: "none", officer_review: "none", need_info: "need_info", manager_review: "escalate", council_review: "escalate",
  approved: "approve", rejected: "reject",
};

const Tag = ({ tone, icon, children }: { tone: string; icon: IconName; children: string }) => (
  <span className={`tag ${tone}`}><Icon name={icon} size={11} stroke={3.5} />{children}</span>
);

export const StatusTag = ({ status }: { status: Status }) => <Tag tone={TONE[status]} icon={TONE[status]}>{STATUS[status]}</Tag>;

/** Trạng thái hồ sơ, kèm tiến độ AI khi hồ sơ còn ở bước chuyên viên. */
export const Tags = ({ row }: { row: ApplicationRow }) => (
  <span className="tags">
    <StatusTag status={row.status} />
    {row.status === "officer_review" && (
      isActive(row.run_status) ? <Tag tone="none" icon="rerun">AI đang xử lý</Tag>
        : row.decision ? <Tag tone={row.decision} icon={row.decision}>{`AI: ${DECISION[row.decision]}`}</Tag>
        : row.run_status === "failed" ? <Tag tone="reject" icon="failed">AI chạy lỗi</Tag> : null
    )}
  </span>
);
