import { motion } from "framer-motion";
import { ArrowRight, Bot, CheckCircle2, Clock, Search, ShieldCheck, Sparkles } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { useGet, type ApplicationRow, type Role, type Status, type View } from "../api";
import { ROLE, STATUS, VIEW, day, initials, vnd } from "../format";
import { Icon } from "../icons";
import { Tags } from "../Tags";

type BoardStats = {
  total_apps: number;
  total_amount: number;
  by_status: Partial<Record<Status, number>>;
  ai_runs_total: number;
};

type BoardData = {
  groups: { view: View; total: number; items: ApplicationRow[] }[];
  stats?: BoardStats;
};

const DIST_ORDER: { key: Status; color: string }[] = [
  { key: "officer_review", color: "#2563eb" },
  { key: "manager_review", color: "#7c3aed" },
  { key: "council_review", color: "#4f46e5" },
  { key: "need_info", color: "#d97706" },
  { key: "approved", color: "#059669" },
  { key: "rejected", color: "#dc2626" },
  { key: "draft", color: "#94a3b8" },
];

const EMPTY: Partial<Record<View, string>> = {
  mine: "Chưa có hồ sơ nào chờ bạn quyết định. Hãy nhận thêm ở danh sách “Chưa ai nhận”.",
  manager_review: "Hiện không có hồ sơ nào chờ trưởng phòng duyệt.",
  council_review: "Hiện không có hồ sơ nào chờ Hội đồng tín dụng duyệt.",
};

function AiStatusBadge({ row }: { row: ApplicationRow }) {
  if (row.run_status === "running" || row.run_status === "queued") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-2.5 py-0.5 text-xs font-medium text-blue-700">
        <Clock size={12} className="animate-spin" />
        Đang chạy AI
      </span>
    );
  }
  if (row.run_status === "succeeded" || row.decision) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
        <CheckCircle2 size={12} />
        Đã có đề xuất
      </span>
    );
  }
  if (row.run_status === "failed") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-2.5 py-0.5 text-xs font-medium text-rose-700">
        AI lỗi
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600">
      <Bot size={12} />
      Chưa chạy AI
    </span>
  );
}

/** Biểu đồ Donut SVG hiển thị tỷ trọng trạng thái danh mục. */
function StatusDonut({ byStatus, total }: { byStatus: Partial<Record<Status, number>>; total: number }) {
  const size = 164;
  const stroke = 20;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;

  const segments = useMemo(() => {
    if (!total) return [];
    let offset = 0;
    return DIST_ORDER.flatMap(({ key, color }) => {
      const count = byStatus[key] ?? 0;
      if (!count) return [];
      const len = (count / total) * c;
      const seg = { key, color, count, pct: Math.round((count / total) * 100), len, offset };
      offset += len;
      return [seg];
    });
  }, [byStatus, total, c]);

  return (
    <div className="flex flex-col items-center gap-5 sm:flex-row sm:items-center">
      <div className="relative shrink-0">
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90" role="img" aria-label="Biểu đồ cơ cấu trạng thái hồ sơ">
          <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#f1f5f9" strokeWidth={stroke} />
          {segments.map((s) => (
            <circle
              key={s.key}
              cx={size / 2}
              cy={size / 2}
              r={r}
              fill="none"
              stroke={s.color}
              strokeWidth={stroke}
              strokeDasharray={`${Math.max(0, s.len - 2)} ${c}`}
              strokeDashoffset={-s.offset}
              strokeLinecap="butt"
            />
          ))}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
          <span className="text-3xl font-bold tracking-tight text-slate-900">{total}</span>
          <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">Hồ sơ</span>
        </div>
      </div>

      <ul className="grid w-full gap-2 text-xs">
        {segments.map((s) => (
          <li key={s.key} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-1.5">
            <span className="inline-flex items-center gap-2 text-slate-700">
              <span className="h-2.5 w-2.5 rounded-full" style={{ background: s.color }} />
              {STATUS[s.key]}
            </span>
            <span className="font-semibold text-slate-900">
              {s.count} <span className="font-normal text-slate-400">({s.pct}%)</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

type ChartMode = "tier" | "term";

/** Biểu đồ cột từ dữ liệu hồ sơ thực tế: phân bổ theo hạn mức thẩm quyền hoặc kỳ hạn vay. */
function PortfolioBarChart({ items }: { items: ApplicationRow[] }) {
  const [mode, setMode] = useState<ChartMode>("tier");
  const [hovered, setHovered] = useState<string | null>(null);

  const buckets = useMemo(() => {
    if (mode === "tier") {
      const defs = [
        { id: "t1", label: "≤ 200 triệu", sub: "Chuyên viên", match: (a: ApplicationRow) => a.amount <= 200_000_000 },
        { id: "t2", label: "200 – 500 tr", sub: "Trưởng phòng", match: (a: ApplicationRow) => a.amount > 200_000_000 && a.amount <= 500_000_000 },
        { id: "t3", label: "> 500 triệu", sub: "Hội đồng", match: (a: ApplicationRow) => a.amount > 500_000_000 },
      ];
      return defs.map((d) => {
        const list = items.filter(d.match);
        return { ...d, count: list.length, sum: list.reduce((acc, x) => acc + x.amount, 0) };
      });
    }
    const defs = [
      { id: "m1", label: "≤ 12 tháng", sub: "Ngắn hạn", match: (a: ApplicationRow) => a.term_months <= 12 },
      { id: "m2", label: "13 – 24 th", sub: "Trung hạn", match: (a: ApplicationRow) => a.term_months > 12 && a.term_months <= 24 },
      { id: "m3", label: "25 – 36 th", sub: "Tiêu chuẩn", match: (a: ApplicationRow) => a.term_months > 24 && a.term_months <= 36 },
      { id: "m4", label: "> 36 tháng", sub: "Dài hạn", match: (a: ApplicationRow) => a.term_months > 36 },
    ];
    return defs.map((d) => {
      const list = items.filter(d.match);
      return { ...d, count: list.length, sum: list.reduce((acc, x) => acc + x.amount, 0) };
    });
  }, [items, mode]);

  const maxSum = Math.max(1, ...buckets.map((b) => b.sum));

  return (
    <div className="flex h-full flex-col justify-between">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-bold text-slate-900">Biểu đồ quy mô khoản vay</h2>
          <p className="text-xs text-slate-500">Tổng hợp từ {items.length} hồ sơ trong hàng đợi hiện tại</p>
        </div>
        <div className="inline-flex rounded-xl bg-slate-100 p-1 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setMode("tier")}
            className={`rounded-lg px-3 py-1 transition ${mode === "tier" ? "bg-white text-slate-900 shadow-xs" : "text-slate-500 hover:text-slate-900"}`}
          >
            Theo thẩm quyền
          </button>
          <button
            type="button"
            onClick={() => setMode("term")}
            className={`rounded-lg px-3 py-1 transition ${mode === "term" ? "bg-white text-slate-900 shadow-xs" : "text-slate-500 hover:text-slate-900"}`}
          >
            Theo kỳ hạn
          </button>
        </div>
      </div>

      <div className="mt-6 grid h-52 grid-cols-3 items-end gap-4 sm:gap-6" style={{ gridTemplateColumns: `repeat(${buckets.length}, minmax(0, 1fr))` }}>
        {buckets.map((b, idx) => {
          const pct = b.sum > 0 ? Math.max(10, Math.round((b.sum / maxSum) * 100)) : 4;
          const isHot = hovered === b.id || (hovered === null && idx === 0 && b.sum > 0);
          return (
            <div
              key={b.id}
              onMouseEnter={() => setHovered(b.id)}
              onMouseLeave={() => setHovered(null)}
              className="flex h-full flex-col items-center justify-end gap-2"
            >
              <div className="text-center">
                <div className="text-xs font-bold text-slate-900">{b.count} HS</div>
                <div className="text-[11px] font-medium text-slate-400">{b.sum > 0 ? `${Math.round(b.sum / 1_000_000)} tr` : "0"}</div>
              </div>
              <div className="relative flex h-32 w-full max-w-16 items-end justify-center rounded-xl bg-slate-100/80 p-1">
                <motion.div
                  initial={{ height: 0 }}
                  animate={{ height: `${pct}%` }}
                  transition={{ duration: 0.55, delay: idx * 0.06, ease: "easeOut" }}
                  className={`w-full rounded-lg transition-colors ${
                    isHot ? "bg-slate-900" : "bg-blue-600/85 hover:bg-slate-900"
                  }`}
                  title={`${b.label}: ${b.count} hồ sơ · ${vnd(b.sum)}`}
                />
              </div>
              <div className="text-center leading-tight">
                <div className="text-xs font-semibold text-slate-800">{b.label}</div>
                <div className="text-[11px] text-slate-400">{b.sub}</div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** Bảng điều phối tổng quan & hàng đợi thẩm định theo bố cục Bento tách lớp. */
export function Board({ role }: { role: Role }) {
  const board = useGet<BoardData>("/board");
  const stats = board.data?.stats;
  const groups = board.data?.groups ?? [];
  const [selectedView, setSelectedView] = useState<View | null>(null);
  const [query, setQuery] = useState("");

  const firstActive = groups.find((g) => g.total > 0)?.view ?? groups[0]?.view ?? null;
  const activeView = groups.some((g) => g.view === selectedView) ? selectedView : firstActive;
  const currentGroup = groups.find((g) => g.view === activeView) ?? null;

  const uniqueItems = useMemo(() => {
    const map = new Map<string, ApplicationRow>();
    for (const g of groups) for (const it of g.items) map.set(it.app_id, it);
    return [...map.values()];
  }, [groups]);

  const byStatus = stats?.by_status ?? {};
  const approved = byStatus.approved ?? 0;
  const rejected = byStatus.rejected ?? 0;
  const doneCount = approved + rejected;
  const pendingCount = groups.reduce((acc, g) => acc + g.total, 0);
  const totalApps = stats?.total_apps ?? 0;
  const avgAmount = totalApps > 0 && stats ? Math.round(stats.total_amount / totalApps) : 0;
  const approvalRate = doneCount > 0 ? Math.round((approved / doneCount) * 100) : null;

  const needle = query.trim().toLowerCase();
  const visibleItems = (currentGroup?.items ?? []).filter((a) =>
    !needle || a.applicant_name.toLowerCase().includes(needle) || a.app_id.toLowerCase().includes(needle),
  );

  return (
    <main className="flex-1 min-w-0 overflow-y-auto bg-[#ebeff5] px-6 py-7 lg:px-9">
      <div className="mx-auto max-w-[86rem] space-y-5">
        {/* Top Command Header */}
        <header className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-2xl font-bold tracking-tight text-slate-900">Tổng quan công việc</h1>
              <span className="inline-flex items-center gap-1 rounded-full bg-white px-3 py-1 text-xs font-semibold text-slate-700 shadow-xs ring-1 ring-slate-200/80">
                <ShieldCheck size={13} className="text-blue-600" />
                {ROLE[role]}
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/10 px-2.5 py-1 text-[11px] font-semibold text-emerald-700">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                Bedrock sẵn sàng
              </span>
            </div>
            <p className="mt-1 text-sm text-slate-500">
              Điều phối danh mục tín dụng, theo dõi tiến độ phê duyệt và đối chiếu chính sách AI
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <Link
              className="inline-flex items-center gap-2 rounded-xl bg-white px-4 py-2 text-sm font-semibold text-slate-700 shadow-xs ring-1 ring-slate-200 transition hover:bg-slate-50"
              to="/chinh-sach"
            >
              <Icon name="file" size={16} />
              Thư viện chính sách
            </Link>
            {role === "officer" && (
              <Link
                className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800"
                to="/ho-so/moi"
              >
                <Icon name="plus" size={16} stroke={2.2} />
                Tạo hồ sơ mới
              </Link>
            )}
          </div>
        </header>

        {board.error && <p className="warn" role="alert">{board.error.message}</p>}

        {!board.data && !board.error && (
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4" role="status">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="rounded-2xl bg-white p-5 shadow-sm ring-1 ring-slate-200/70">
                <div className="sk" /><div className="sk" />
              </div>
            ))}
          </div>
        )}

        {board.data && (
          <>
            {/* Hàng 1: 4 Thẻ KPI tách lớp rõ rệt (1 Hero Dark + 3 Light/Tinted) */}
            <motion.section
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.3 }}
              className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4"
              aria-label="Chỉ số tổng quan"
            >
              <Link
                to="/ho-so?view=all"
                className="group rounded-2xl bg-slate-900 p-5 text-white shadow-md transition hover:-translate-y-0.5 hover:bg-slate-800"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">Tổng danh mục</span>
                  <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-white/10 text-teal-300">
                    <Icon name="folder" size={16} />
                  </span>
                </div>
                <div className="mt-3 flex items-baseline gap-1.5">
                  <strong className="text-3xl font-bold tracking-tight">{totalApps}</strong>
                  <span className="text-sm font-medium text-slate-400">hồ sơ</span>
                </div>
                <div className="mt-2 flex items-center justify-between text-xs text-slate-300">
                  <span className="font-semibold text-white">{stats ? vnd(stats.total_amount) : "—"}</span>
                  {avgAmount > 0 && <span className="text-slate-400">TB {vnd(avgAmount)}</span>}
                </div>
              </Link>

              <Link
                to={`/ho-so?view=${firstActive ?? "all"}`}
                className="group rounded-2xl bg-white p-5 shadow-sm ring-1 ring-slate-200/80 transition hover:-translate-y-0.5 hover:ring-blue-300 hover:shadow-md"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">Đang chờ xử lý</span>
                  <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-amber-50 text-amber-600">
                    <Icon name="need_info" size={16} />
                  </span>
                </div>
                <div className="mt-3 flex items-baseline gap-1.5">
                  <strong className="text-3xl font-bold tracking-tight text-blue-600">{pendingCount}</strong>
                  <span className="text-sm font-medium text-slate-500">hồ sơ</span>
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  {groups.filter((g) => g.total > 0).length} nhóm hàng đợi đang có việc
                </p>
              </Link>

              <Link
                to="/ho-so?view=done"
                className="group rounded-2xl bg-[#eef3ff] p-5 shadow-sm ring-1 ring-blue-200/70 transition hover:-translate-y-0.5 hover:ring-blue-400 hover:shadow-md"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wider text-slate-600">Đã ra quyết định</span>
                  <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-700">
                    <Icon name="approve" size={16} />
                  </span>
                </div>
                <div className="mt-3 flex items-baseline gap-2">
                  <strong className="text-3xl font-bold tracking-tight text-slate-900">{doneCount}</strong>
                  {approvalRate !== null && (
                    <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-xs font-semibold text-emerald-800">
                      {approvalRate}% duyệt
                    </span>
                  )}
                </div>
                <p className="mt-2 text-xs text-slate-600">{approved} duyệt · {rejected} từ chối</p>
              </Link>

              <div className="rounded-2xl bg-white p-5 shadow-sm ring-1 ring-slate-200/80">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">AI Underwriting</span>
                  <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-violet-50 text-violet-600">
                    <Sparkles size={16} />
                  </span>
                </div>
                <div className="mt-3 flex items-baseline gap-1.5">
                  <strong className="text-3xl font-bold tracking-tight text-slate-900">{stats?.ai_runs_total ?? 0}</strong>
                  <span className="text-sm font-medium text-slate-500">lượt chạy</span>
                </div>
                <p className="mt-2 text-xs text-slate-500">Đối chiếu song song với rules.py</p>
              </div>
            </motion.section>

            {/* Hàng 2: Biểu đồ (Bar Chart + Donut Chart) */}
            <section className="grid grid-cols-1 gap-5 lg:grid-cols-12" aria-label="Biểu đồ phân tích danh mục">
              <div className="rounded-2xl bg-white p-6 shadow-sm ring-1 ring-slate-200/80 lg:col-span-7">
                <PortfolioBarChart items={uniqueItems} />
              </div>

              <div className="flex flex-col justify-between rounded-2xl bg-white p-6 shadow-sm ring-1 ring-slate-200/80 lg:col-span-5">
                <div className="mb-4 flex items-baseline justify-between">
                  <h2 className="text-base font-bold text-slate-900">Cơ cấu trạng thái</h2>
                  <span className="text-xs font-medium text-slate-400">Toàn bộ danh mục</span>
                </div>
                <StatusDonut byStatus={byStatus} total={totalApps} />
              </div>
            </section>

            {/* Hàng 3: Hàng đợi xử lý (8 cột) + Khung thẩm quyền (4 cột) */}
            <section className="grid grid-cols-1 gap-5 lg:grid-cols-12" aria-label="Hàng đợi và thẩm quyền">
              <div className="overflow-hidden rounded-2xl bg-white shadow-sm ring-1 ring-slate-200/80 lg:col-span-8">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
                  <div className="flex flex-wrap items-center gap-1.5" role="tablist" aria-label="Nhóm công việc">
                    {groups.map((g) => {
                      const selected = g.view === activeView;
                      return (
                        <button
                          key={g.view}
                          type="button"
                          role="tab"
                          aria-selected={selected}
                          onClick={() => setSelectedView(g.view)}
                          className={`inline-flex items-center gap-2 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                            selected
                              ? "bg-slate-900 text-white shadow-xs"
                              : "bg-slate-100 text-slate-600 hover:bg-slate-200/80 hover:text-slate-900"
                          }`}
                        >
                          <span>{VIEW[g.view]}</span>
                          <span className={`rounded-full px-1.5 py-0.5 text-[11px] ${selected ? "bg-white/20 text-white" : "bg-white text-slate-700"}`}>
                            {g.total}
                          </span>
                        </button>
                      );
                    })}
                  </div>

                  <div className="flex items-center gap-2">
                    <label className="relative flex items-center">
                      <Search size={14} className="pointer-events-none absolute left-3 text-slate-400" />
                      <input
                        type="search"
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        placeholder="Lọc mã hoặc tên..."
                        className="h-8 w-44 rounded-xl border border-slate-200 bg-slate-50 pr-3 pl-8 text-xs text-slate-900 outline-none transition focus:border-blue-500 focus:bg-white sm:w-52"
                      />
                    </label>
                    {currentGroup && currentGroup.total > currentGroup.items.length && (
                      <Link
                        className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:border-blue-300 hover:text-blue-600"
                        to={`/ho-so?view=${currentGroup.view}`}
                      >
                        Tất cả ({currentGroup.total})
                        <ArrowRight size={13} />
                      </Link>
                    )}
                  </div>
                </div>

                {visibleItems.length === 0 ? (
                  <div className="px-6 py-12 text-center">
                    <b className="text-sm font-semibold text-slate-900">
                      {needle ? `Không tìm thấy hồ sơ khớp “${query}”` : "Không có hồ sơ nào trong nhóm này"}
                    </b>
                    <p className="mt-1 text-xs text-slate-500">
                      {needle
                        ? "Thử tìm theo mã như APP-001 hoặc xóa bộ lọc tìm kiếm."
                        : (currentGroup && EMPTY[currentGroup.view]) ?? "Bạn có thể chuyển sang nhóm hàng đợi khác ở phía trên."}
                    </p>
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full border-collapse text-left text-sm">
                      <thead>
                        <tr className="border-b border-slate-100 bg-slate-50/70 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                          <th className="px-5 py-2.5">Khách hàng</th>
                          <th className="px-4 py-2.5">Khoản vay</th>
                          <th className="px-4 py-2.5">Tiến trình AI</th>
                          <th className="px-4 py-2.5">Trạng thái</th>
                          <th className="px-5 py-2.5 text-right" />
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {visibleItems.map((a) => (
                          <tr key={a.app_id} className="transition hover:bg-slate-50">
                            <td className="px-5 py-3">
                              <Link className="flex items-center gap-3 text-inherit no-underline" to={`/ho-so/${a.app_id}?view=${currentGroup?.view ?? "all"}`}>
                                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-xs font-bold text-slate-700" aria-hidden="true">
                                  {initials(a.applicant_name)}
                                </span>
                                <span className="grid">
                                  <b className="font-semibold text-slate-900">{a.applicant_name}</b>
                                  <span className="text-xs text-slate-500">
                                    {a.app_id} · {a.income_type === "salary" ? "Hưởng lương" : "Tự kinh doanh"} · {day(a.submitted_date)}
                                  </span>
                                </span>
                              </Link>
                            </td>
                            <td className="whitespace-nowrap px-4 py-3">
                              <div className="font-semibold text-slate-900">{vnd(a.amount)}</div>
                              <div className="text-xs text-slate-500">{a.term_months} tháng</div>
                            </td>
                            <td className="whitespace-nowrap px-4 py-3">
                              <AiStatusBadge row={a} />
                            </td>
                            <td className="px-4 py-3"><Tags row={a} /></td>
                            <td className="whitespace-nowrap px-5 py-3 text-right">
                              <Link
                                className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 transition hover:border-slate-900 hover:bg-slate-900 hover:text-white"
                                to={`/ho-so/${a.app_id}?view=${currentGroup?.view ?? "all"}`}
                              >
                                Mở
                                <ArrowRight size={12} />
                              </Link>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Khung thẩm quyền & Quy tắc kiểm soát */}
              <div className="flex flex-col justify-between rounded-2xl bg-[#f7f8fb] p-6 shadow-sm ring-1 ring-slate-200/80 lg:col-span-4">
                <div>
                  <div className="flex items-center justify-between">
                    <h2 className="text-base font-bold text-slate-900">Khung thẩm quyền</h2>
                    <Link to="/chinh-sach" className="text-xs font-semibold text-blue-600 hover:underline">Xem chính sách</Link>
                  </div>
                  <p className="mt-1 text-xs text-slate-500">Hạn mức phê duyệt theo quy định CP-04 &amp; CP-06</p>

                  <dl className="mt-5 space-y-3 text-xs">
                    <div className="flex items-center justify-between rounded-xl bg-white p-3.5 shadow-2xs ring-1 ring-slate-200/70">
                      <dt className="font-medium text-slate-600">Cấp 1 · Chuyên viên</dt>
                      <dd className="font-bold text-slate-900">≤ 200 triệu đ</dd>
                    </div>
                    <div className="flex items-center justify-between rounded-xl bg-white p-3.5 shadow-2xs ring-1 ring-slate-200/70">
                      <dt className="font-medium text-slate-600">Cấp 2 · Trưởng phòng</dt>
                      <dd className="font-bold text-slate-900">200 – 500 triệu đ</dd>
                    </div>
                    <div className="flex items-center justify-between rounded-xl bg-white p-3.5 shadow-2xs ring-1 ring-slate-200/70">
                      <dt className="font-medium text-slate-600">Cấp 3 · Hội đồng</dt>
                      <dd className="font-bold text-slate-900">&gt; 500 tr / NV FinCo</dd>
                    </div>
                  </dl>
                </div>

                <div className="mt-5 rounded-xl bg-slate-900 p-4 text-xs leading-relaxed text-slate-300">
                  <div className="mb-1 flex items-center gap-1.5 font-semibold text-teal-300">
                    <ShieldCheck size={14} />
                    Nguyên tắc kiểm soát
                  </div>
                  Mọi hồ sơ vượt trần DTI hoặc sai lệch với luật đều bị khóa tự duyệt ở tầng API. Người đã chuyển cấp trên không tự duyệt ở cấp trên.
                </div>
              </div>
            </section>
          </>
        )}
      </div>
    </main>
  );
}
