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
  <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true" className="shrink-0">
    <defs>
      <linearGradient id="finco-g" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stopColor="#2dd4bf" />
        <stop offset="100%" stopColor="#2563eb" />
      </linearGradient>
    </defs>
    <rect width="32" height="32" rx="9" fill="url(#finco-g)" />
    <path d="M10 23V9h12M10 16h9" fill="none" stroke="#ffffff" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
