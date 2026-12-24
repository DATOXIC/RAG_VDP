const PATHS = {
  overview: "M4 4h7v7H4zM13 4h7v4h-7zM13 11h7v9h-7zM4 14h7v6H4z",
  folder: "M3 6h6l2 3h10v10H3z",
  chat: "M4 5h16v11H11l-5 4v-4H4z",
  list: "M8 6h12M8 12h12M8 18h12M4 6h.5M4 12h.5M4 18h.5",
  logout: "M10 4H4v16h6M9 12h11M16 8l4 4-4 4",
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16 16l5 5",
  rerun: "M20 11a8 8 0 1 0-2 6M20 4v7h-7",
  back: "M19 12H5M11 6l-6 6 6 6",
  money: "M3 7h18v12H3zM3 11h18M7 15h4",
  person: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c1-5 15-5 16 0",
  file: "M6 3h8l4 4v14H6zM14 3v4h4",
  pencil: "M4 20l4-1L19 8l-3-3L5 16zM14 7l3 3",
  approve: "M5 12.5l4.5 4.5L19 7.5",
  reject: "M6 6l12 12M18 6L6 18",
  escalate: "M12 19V5M6 11l6-6 6 6",
  need_info: "M12 4v10M12 18v2",
  none: "M6 12h12",
  plus: "M12 5v14M5 12h14",
  reopen: "M4 9h11a5 5 0 0 1 0 10H9M8 5L4 9l4 4",
  failed: "M12 4l9 16H3zM12 10v4M12 16.5v1",
};
export type IconName = keyof typeof PATHS;

export const Icon = ({ name, size = 18, stroke = 2 }: { name: IconName; size?: number; stroke?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={stroke} aria-hidden="true"><path d={PATHS[name]} /></svg>
);

export const Logo = () => (
  <svg width="34" height="34" viewBox="0 0 32 32" aria-hidden="true">
    <rect width="32" height="32" rx="9" fill="#35d0bd" /><path d="M10 24V8h13M10 16h10" fill="none" stroke="#0b1529" strokeWidth="4" />
  </svg>
);
