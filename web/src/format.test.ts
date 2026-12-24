import { expect, test } from "vitest";
import type { Step } from "./api";
import { ceiling, day, excerpts, figures, initials, percent, sources, time, vnd } from "./format";

const step = (tool: string, result: string): Step => ({ seq: 1, tool, args: {}, result });

test("tách nguồn chính sách từ kết quả tra cứu", () => {
  const text = "[CP-01 v2 · 2025-04-01]\n4. DTI\nxem [CP-05 v1 · 2024-01-01] trong câu\n\n[CP-05 v1 · 2024-01-01]\nnội dung";
  expect(sources(text)).toEqual([
    { doc: "CP-01", version: "v2", from: "2025-04-01" }, { doc: "CP-05", version: "v1", from: "2024-01-01" }]);
  expect(sources("Error: hỏng")).toEqual([]);
});

test("lấy số liệu của lần tính DTI thành công cuối", () => {
  const ok = `=== KẾT QUẢ TÍNH DTI HỒ SƠ APP-014 ===
- Số tiền vay: 180,000,000 VNĐ, kỳ hạn: 36 tháng, lãi suất: 17.0%/năm
- Khoản trả hàng tháng của khoản vay mới (PMT): 6,417,491 VNĐ
- Thu nhập đủ điều kiện (CP-05): 20,000,000 VNĐ (Công thức: 20,000,000 + 70% × 0)
- Nghĩa vụ nợ hiện tại: 3,000,000 VNĐ
- Tổng nghĩa vụ nợ hàng tháng: 9,417,491 VNĐ
- Tỷ lệ nợ trên thu nhập (DTI): 0.4709 (47.09%)`;
  expect(figures([step("calc_dti", ok), step("calc_dti", "Error: sai")]))
    .toEqual({ payment: 6417491, income: 20000000, debt: 3000000, total: 9417491, ratio: 47.09 });
  expect(figures([])).toBeNull();
  expect(figures([step("calc_dti", "định dạng lạ")])).toBeNull();
});

const cp01 = (v: string, from: string, cap: number) =>
  `[CP-01 ${v} · ${from}]\n4. DTI tối đa\n4.1. Tỷ lệ nợ trên thu nhập (DTI) tối đa được phép là **${cap}%**. Hồ sơ lớn hơn bị từ chối.`;

test("gộp đoạn chính sách theo tài liệu, bỏ đoạn trùng và lần tra lỗi", () => {
  const a = step("search_policy", cp01("v1", "2024-01-01", 50) + "\n\n[CP-05 v1 · 2024-01-01]\nđoạn một");
  const b = step("search_policy", "[CP-05 v1 · 2024-01-01]\nđoạn một\n\n[CP-05 v1 · 2024-01-01]\nđoạn hai");
  const got = excerpts([a, b, step("search_policy", "Error: hỏng")]);
  expect([...got.keys()]).toEqual(["CP-01 v1", "CP-05 v1"]);
  expect(got.get("CP-05 v1")).toBe("đoạn một\n\nđoạn hai");
});

test("trần DTI lấy từ CP-01 đã đọc, không đoán khi có hai phiên bản", () => {
  const v1 = step("search_policy", cp01("v1", "2024-01-01", 50)), v2 = step("search_policy", cp01("v2", "2025-04-01", 45));
  expect(ceiling([v1])).toBe(50);
  expect(ceiling([v1, v2], ["CP-01 v2"])).toBe(45);
  expect(ceiling([v1, v2])).toBeNull();
  expect(ceiling([])).toBeNull();
});

test("định dạng", () => {
  expect(day("2025-03-20")).toBe("20/03/2025");
  expect(vnd(180000000)).toBe("180.000.000 đ");
  expect(time("2026-12-24T09:05:00")).toBe("24/12 09:05");
  expect(percent(47.09)).toBe("47,09%");
  expect(initials("Nguyễn Minh An")).toBe("MA");
  expect(initials("Đỗ An")).toBe("ĐA");
});
