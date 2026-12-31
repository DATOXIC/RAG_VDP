import { motion } from "framer-motion";
import {
  ArrowRight,
  Bot,
  CheckCircle2,
  FileCheck2,
  Lock,
  Scale,
  ShieldCheck,
  Sparkles,
  Users,
} from "lucide-react";
import type { ReactNode } from "react";
import { Logo } from "./icons";

const fadeUp = {
  hidden: { opacity: 0, y: 24 },
  show: { opacity: 1, y: 0, transition: { duration: 0.55, ease: [0.22, 1, 0.36, 1] as const } },
};

const WORKFLOW_STEPS = [
  {
    step: "01",
    icon: FileCheck2,
    title: "Tiếp nhận & Kiểm chứng chứng từ",
    desc: "Chuyên viên tạo hồ sơ, tải CCCD, hợp đồng lao động, sao kê lên S3 riêng tư. Hệ thống tự kiểm đủ giấy tờ bắt buộc theo loại thu nhập.",
    badge: "S3 Presigned · PDF / Ảnh",
  },
  {
    step: "02",
    icon: Bot,
    title: "AI Agent & Luật chính sách song song",
    desc: "AI tra cứu đúng phiên bản chính sách theo ngày nộp, tính DTI và đề xuất quyết định. Song song đó, bộ luật xác định kiểm tra chéo và gắn cờ ngay nếu có sai lệch.",
    badge: "Amazon Bedrock · Rules Engine",
  },
  {
    step: "03",
    icon: Users,
    title: "Phê duyệt 3 cấp & Nhật ký bất biến",
    desc: "Phân quyền chặt theo hạn mức (Chuyên viên ≤ 200tr, Trưởng phòng ≤ 500tr, Hội đồng > 500tr). Mọi quyết định và lịch sử xem hồ sơ đều được lưu vết.",
    badge: "4-Eyes Principle · Audit Log",
  },
];

const GUARDRAILS = [
  { icon: Scale, title: "Không bao giờ tự duyệt vượt trần", text: "Code chặn cứng mọi quyết định vượt ngưỡng DTI hoặc vượt thẩm quyền phê duyệt, kể cả khi gọi thẳng API." },
  { icon: Sparkles, title: "Copilot gắn ngữ cảnh hồ sơ", text: "Hỏi đáp trực tiếp trên từng hồ sơ vay với trích dẫn chính xác điều khoản và phiên bản chính sách hiệu lực." },
  { icon: Lock, title: "Xác thực Cognito & Phân quyền 5 vai trò", text: "Tách bạch quyền giữa Chuyên viên, Trưởng phòng, Hội đồng, Tuân thủ và Quản trị. Dữ liệu cá nhân được ẩn khỏi prompt." },
];

/** Cổng thông báo lỗi / mất kết nối gọn gàng. */
export function StatusGate({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="grid min-h-dvh place-items-center bg-slate-950 p-6">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-white p-8 shadow-2xl">
        <div className="mb-6 flex items-center gap-2.5 text-lg font-bold text-slate-900">
          <Logo />
          <span>FinCo</span>
        </div>
        <h1 className="text-xl font-bold text-slate-900">{title}</h1>
        <div className="mt-2 mb-6 text-sm leading-relaxed text-slate-600">{children}</div>
      </div>
    </main>
  );
}

/** Cổng đăng nhập phong cách Fintech hiện đại (cuộn mượt + minh họa động). */
export function LoginGate({ onSignIn }: { onSignIn: () => void }) {
  return (
    <div className="min-h-dvh bg-slate-950 text-slate-100 selection:bg-teal-400/30">
      {/* Thanh điều hướng kính mờ */}
      <header className="sticky top-0 z-40 border-b border-white/10 bg-slate-950/80 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-3.5">
          <div className="flex items-center gap-3">
            <Logo />
            <div className="leading-tight">
              <span className="block text-sm font-bold tracking-tight text-white">FinCo</span>
              <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-400">Credit Workbench</span>
            </div>
          </div>
          <nav className="hidden items-center gap-7 text-sm font-medium text-slate-300 md:flex">
            <a href="#quy-trinh" className="transition hover:text-white">Quy trình</a>
            <a href="#kiem-soat" className="transition hover:text-white">Kiểm soát rủi ro</a>
            <a href="#bat-dau" className="transition hover:text-white">Bắt đầu</a>
          </nav>
          <button
            type="button"
            onClick={onSignIn}
            className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-500"
          >
            Đăng nhập
            <ArrowRight size={15} />
          </button>
        </div>
      </header>

      {/* Hero Split-Screen + Thẻ mô phỏng bàn xử lý động */}
      <section className="relative overflow-hidden border-b border-white/10">
        <div className="pointer-events-none absolute -top-40 left-1/2 h-[32rem] w-[56rem] -translate-x-1/2 rounded-full bg-gradient-to-tr from-blue-600/25 via-teal-400/15 to-indigo-600/20 blur-3xl" />

        <div className="relative mx-auto grid max-w-7xl grid-cols-1 items-center gap-12 px-6 py-20 lg:grid-cols-12 lg:py-24">
          <motion.div
            initial="hidden"
            animate="show"
            variants={{ show: { transition: { staggerChildren: 0.08 } } }}
            className="space-y-6 lg:col-span-6"
          >
            <motion.div variants={fadeUp} className="inline-flex items-center gap-2 rounded-full border border-teal-400/30 bg-teal-400/10 px-3.5 py-1 text-xs font-semibold text-teal-300">
              <Sparkles size={13} />
              <span>AI Underwriting · Human-in-the-Loop</span>
            </motion.div>

            <motion.h1 variants={fadeUp} className="text-4xl font-bold tracking-tight text-white sm:text-5xl lg:leading-[1.12]">
              Thẩm định tín dụng{" "}
              <span className="bg-gradient-to-r from-teal-300 to-blue-400 bg-clip-text text-transparent">
                chính xác và minh bạch
              </span>{" "}
              trên từng hồ sơ.
            </motion.h1>

            <motion.p variants={fadeUp} className="max-w-xl text-base leading-relaxed text-slate-300">
              Cổng làm việc nội bộ dành cho chuyên viên tín dụng, trưởng phòng, hội đồng và bộ phận tuân thủ.
              AI đề xuất kèm căn cứ chính sách, bộ luật kiểm tra chéo tự động, con người ra quyết định cuối cùng.
            </motion.p>

            <motion.div variants={fadeUp} className="flex flex-wrap items-center gap-3 pt-2">
              <button
                type="button"
                onClick={onSignIn}
                className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-6 py-3 text-sm font-semibold text-white shadow-lg shadow-blue-600/25 transition hover:bg-blue-500"
              >
                Đăng nhập tài khoản nhân viên
                <ArrowRight size={16} />
              </button>
              <a
                href="#quy-trinh"
                className="inline-flex items-center gap-2 rounded-xl border border-white/15 bg-white/5 px-5 py-3 text-sm font-semibold text-slate-200 transition hover:bg-white/10"
              >
                Xem quy trình
              </a>
            </motion.div>

            <motion.dl variants={fadeUp} className="grid grid-cols-3 gap-4 border-t border-white/10 pt-6">
              <div>
                <dt className="text-xs text-slate-400">Phân cấp duyệt</dt>
                <dd className="mt-0.5 text-lg font-bold text-white">3 cấp · 5 vai trò</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-400">Kiểm tra chéo</dt>
                <dd className="mt-0.5 text-lg font-bold text-white">100% theo luật</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-400">Truy xuất nguồn</dt>
                <dd className="mt-0.5 text-lg font-bold text-white">Theo ngày nộp</dd>
              </div>
            </motion.dl>
          </motion.div>

          {/* Minh họa động mô phỏng Bàn xử lý FinCo */}
          <motion.div
            initial={{ opacity: 0, y: 28, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            transition={{ duration: 0.65, delay: 0.15, ease: [0.22, 1, 0.36, 1] }}
            className="lg:col-span-6"
          >
            <motion.div
              animate={{ y: [0, -6, 0] }}
              transition={{ duration: 6, repeat: Infinity, ease: "easeInOut" }}
              className="rounded-2xl border border-white/15 bg-slate-900/90 p-5 shadow-2xl backdrop-blur"
            >
              <div className="flex items-center justify-between border-b border-white/10 pb-3.5">
                <div className="flex items-center gap-3">
                  <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-500/20 text-sm font-bold text-blue-300">
                    NA
                  </span>
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-white">Hồ sơ APP-014</span>
                      <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                        Khớp chính sách
                      </span>
                    </div>
                    <span className="text-xs text-slate-400">Vay tiêu dùng · 150.000.000 đ · 24 tháng</span>
                  </div>
                </div>
                <span className="hidden rounded-lg border border-white/10 bg-white/5 px-2.5 py-1 text-xs font-medium text-slate-300 sm:inline-block">
                  CP-01 v1
                </span>
              </div>

              {/* Thước DTI động */}
              <div className="mt-4 rounded-xl border border-white/10 bg-slate-950/70 p-4">
                <div className="flex items-baseline justify-between text-xs">
                  <span className="font-medium text-slate-400">Tỷ lệ nợ trên thu nhập (DTI)</span>
                  <span className="font-bold text-teal-300">47,09% / Trần 50%</span>
                </div>
                <div className="relative mt-2.5 h-3 overflow-hidden rounded-full bg-slate-800">
                  <motion.div
                    initial={{ width: 0 }}
                    animate={{ width: "74%" }}
                    transition={{ duration: 1.1, delay: 0.4, ease: "easeOut" }}
                    className="h-full rounded-full bg-gradient-to-r from-blue-500 to-teal-400"
                  />
                </div>
              </div>

              {/* Hai thẻ so sánh Luật & AI */}
              <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="rounded-xl border border-emerald-500/25 bg-emerald-500/10 p-3.5">
                  <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-emerald-300">
                    <CheckCircle2 size={13} />
                    Luật chính sách
                  </div>
                  <p className="mt-1 text-sm font-semibold text-white">Đề nghị duyệt</p>
                  <p className="mt-0.5 text-xs text-slate-300">Đủ chứng từ · Trong trần DTI 50%</p>
                </div>

                <div className="rounded-xl border border-blue-500/25 bg-blue-500/10 p-3.5">
                  <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-blue-300">
                    <Sparkles size={13} />
                    AI Underwriter
                  </div>
                  <p className="mt-1 text-sm font-semibold text-white">Đề nghị duyệt</p>
                  <p className="mt-0.5 text-xs text-slate-300">Trích dẫn CP-01 v1 · Chờ người duyệt</p>
                </div>
              </div>
            </motion.div>
          </motion.div>
        </div>
      </section>

      {/* Phần cuộn 1: Quy trình 3 bước */}
      <section id="quy-trinh" className="mx-auto max-w-7xl px-6 py-20">
        <motion.div
          initial="hidden"
          whileInView="show"
          viewport={{ once: true, amount: 0.25 }}
          variants={fadeUp}
          className="max-w-2xl"
        >
          <span className="text-xs font-bold uppercase tracking-widest text-teal-400">Quy trình khép kín</span>
          <h2 className="mt-2 text-3xl font-bold tracking-tight text-white">
            Từ lúc nộp hồ sơ đến quyết định cuối cùng
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-slate-400">
            AI đảm nhận phần đọc hồ sơ và tra cứu chính sách; code đảm bảo rào chắn an toàn; chuyên viên giữ toàn quyền phê duyệt.
          </p>
        </motion.div>

        <div className="mt-12 grid grid-cols-1 gap-6 md:grid-cols-3">
          {WORKFLOW_STEPS.map((item, idx) => {
            const StepIcon = item.icon;
            return (
              <motion.article
                key={item.step}
                initial={{ opacity: 0, y: 24 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.25 }}
                transition={{ duration: 0.5, delay: idx * 0.1 }}
                className="flex flex-col justify-between rounded-2xl border border-white/10 bg-slate-900/70 p-6 transition hover:border-blue-500/40"
              >
                <div>
                  <div className="flex items-center justify-between">
                    <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-500/15 text-blue-300">
                      <StepIcon size={20} />
                    </span>
                    <span className="font-mono text-xs font-bold text-slate-500">BƯỚC {item.step}</span>
                  </div>
                  <h3 className="mt-5 text-lg font-semibold text-white">{item.title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-slate-400">{item.desc}</p>
                </div>
                <div className="mt-6 border-t border-white/10 pt-3 text-xs font-medium text-teal-300">
                  {item.badge}
                </div>
              </motion.article>
            );
          })}
        </div>
      </section>

      {/* Phần cuộn 2: Kiểm soát rủi ro & Tuân thủ */}
      <section id="kiem-soat" className="border-y border-white/10 bg-slate-900/50">
        <div className="mx-auto max-w-7xl px-6 py-20">
          <motion.div
            initial="hidden"
            whileInView="show"
            viewport={{ once: true, amount: 0.25 }}
            variants={fadeUp}
            className="flex flex-wrap items-end justify-between gap-4"
          >
            <div className="max-w-2xl">
              <span className="text-xs font-bold uppercase tracking-widest text-blue-400">Kiểm soát &amp; Tuân thủ</span>
              <h2 className="mt-2 text-3xl font-bold tracking-tight text-white">
                Thiết kế cho đội ngũ tài chính – tín dụng
              </h2>
            </div>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/5 px-3 py-1 text-xs text-slate-300">
              <ShieldCheck size={14} className="text-teal-400" />
              Dữ liệu giả lập phục vụ nghiên cứu &amp; vận hành thử
            </span>
          </motion.div>

          <div className="mt-10 grid grid-cols-1 gap-6 md:grid-cols-3">
            {GUARDRAILS.map((g, idx) => {
              const GIcon = g.icon;
              return (
                <motion.div
                  key={g.title}
                  initial={{ opacity: 0, y: 20 }}
                  whileInView={{ opacity: 1, y: 0 }}
                  viewport={{ once: true, amount: 0.25 }}
                  transition={{ duration: 0.45, delay: idx * 0.08 }}
                  className="rounded-2xl border border-white/10 bg-slate-950/70 p-6"
                >
                  <GIcon size={22} className="text-teal-400" />
                  <h3 className="mt-4 text-base font-semibold text-white">{g.title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-slate-400">{g.text}</p>
                </motion.div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Phần cuộn 3: CTA cuối trang */}
      <section id="bat-dau" className="mx-auto max-w-5xl px-6 py-20 text-center">
        <motion.div
          initial="hidden"
          whileInView="show"
          viewport={{ once: true, amount: 0.3 }}
          variants={fadeUp}
          className="rounded-3xl border border-blue-500/25 bg-gradient-to-b from-blue-600/15 to-slate-900/90 px-6 py-14 shadow-xl"
        >
          <h2 className="text-3xl font-bold tracking-tight text-white">Sẵn sàng vào bàn xử lý hồ sơ?</h2>
          <p className="mx-auto mt-3 max-w-xl text-sm leading-relaxed text-slate-300">
            Đăng nhập bằng tài khoản nhân viên FinCo để xem danh sách hồ sơ được giao, kiểm tra chứng từ và đối chiếu đề xuất AI.
          </p>
          <button
            type="button"
            onClick={onSignIn}
            className="mt-7 inline-flex items-center gap-2 rounded-xl bg-blue-600 px-7 py-3.5 text-sm font-semibold text-white shadow-lg shadow-blue-600/25 transition hover:bg-blue-500"
          >
            Đăng nhập ngay
            <ArrowRight size={16} />
          </button>
        </motion.div>
      </section>
    </div>
  );
}
