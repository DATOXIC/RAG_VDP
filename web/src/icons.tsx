import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  ArrowUpRight,
  BookOpenCheck,
  Bot,
  BriefcaseBusiness,
  Check,
  ExternalLink,
  Eye,
  Landmark,
  LayoutGrid,
  LogOut,
  Minus,
  PencilLine,
  Plus,
  RefreshCw,
  RotateCcw,
  ScrollText,
  Search,
  Sparkles,
  UserRound,
  X,
  type LucideIcon,
} from "lucide-react";

const ICONS: Record<string, LucideIcon> = {
  overview: LayoutGrid,
  folder: BriefcaseBusiness,
  chat: Bot,
  list: ScrollText,
  logout: LogOut,
  search: Search,
  rerun: RefreshCw,
  back: ArrowLeft,
  money: Landmark,
  person: UserRound,
  file: BookOpenCheck,
  pencil: PencilLine,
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

export const Icon = ({ name, size = 17, stroke = 1.75 }: { name: IconName; size?: number; stroke?: number }) => {
  const Cmp = ICONS[name] ?? BookOpenCheck;
  return <Cmp size={size} strokeWidth={stroke} aria-hidden="true" />;
};

export const Logo = () => (
  <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true" className="shrink-0">
    <defs>
      <linearGradient id="finco-g" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stopColor="#0f172a" />
        <stop offset="100%" stopColor="#1d4ed8" />
      </linearGradient>
    </defs>
    <rect width="32" height="32" rx="9" fill="url(#finco-g)" />
    <path d="M10.5 22.5V9.5h11M10.5 16h8.5" fill="none" stroke="#ffffff" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" />
    <circle cx="22.5" cy="22" r="2.2" fill="#2dd4bf" />
  </svg>
);
