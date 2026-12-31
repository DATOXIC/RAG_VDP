import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  ArrowUpRight,
  Check,
  ExternalLink,
  Eye,
  FileText,
  FolderKanban,
  LayoutDashboard,
  ListChecks,
  LogOut,
  MessageSquareText,
  Minus,
  Pencil,
  Plus,
  RotateCcw,
  RotateCw,
  Search,
  Sparkles,
  User,
  Wallet,
  X,
  type LucideIcon,
} from "lucide-react";

const ICONS: Record<string, LucideIcon> = {
  overview: LayoutDashboard,
  folder: FolderKanban,
  chat: MessageSquareText,
  list: ListChecks,
  logout: LogOut,
  search: Search,
  rerun: RotateCw,
  back: ArrowLeft,
  money: Wallet,
  person: User,
  file: FileText,
  pencil: Pencil,
  approve: Check,
  reject: X,
  escalate: ArrowUpRight,
  need_info: AlertCircle,
  none: Minus,
  plus: Plus,
  reopen: RotateCcw,
  failed: AlertTriangle,
  close: X,
  eye: Eye,
  external: ExternalLink,
  sparkles: Sparkles,
};

export type IconName = keyof typeof ICONS;

export const Icon = ({ name, size = 18, stroke = 1.85 }: { name: IconName; size?: number; stroke?: number }) => {
  const Cmp = ICONS[name] ?? FileText;
  return <Cmp size={size} strokeWidth={stroke} aria-hidden="true" />;
};

export const Logo = () => (
  <svg width="34" height="34" viewBox="0 0 34 34" aria-hidden="true" className="shrink-0">
    <defs>
      <linearGradient id="finco-g" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stopColor="#0f172a" />
        <stop offset="100%" stopColor="#1d4ed8" />
      </linearGradient>
    </defs>
    <rect width="34" height="34" rx="10" fill="url(#finco-g)" />
    <path d="M11 24V10h12M11 17h9" fill="none" stroke="#ffffff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
    <circle cx="24.5" cy="23.5" r="2.5" fill="#2dd4bf" />
  </svg>
);
