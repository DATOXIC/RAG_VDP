import { expect, test } from "vitest";
import type { Step } from "./api";
import { day, dti, sources, vnd } from "./format";

const step = (tool: string, result: string): Step => ({ seq: 1, tool, args: {}, result });

test("tách nguồn chính sách từ kết quả tra cứu", () => {
  const text = "[CP-01 v2 · 2025-04-01]\n4. DTI\nxem [CP-05 v1 · 2024-01-01] trong câu\n\n[CP-05 v1 · 2024-01-01]\nnội dung";
  expect(sources(text)).toEqual([
    { doc: "CP-01", version: "v2", from: "2025-04-01" }, { doc: "CP-05", version: "v1", from: "2024-01-01" }]);
  expect(sources("Error: hỏng")).toEqual([]);
});

test("lấy DTI của lần tính thành công cuối", () => {
  const ok = "- Tỷ lệ nợ trên thu nhập (DTI): 0.4709 (47.09%)";
  expect(dti([step("calc_dti", ok), step("calc_dti", "Error: sai")])).toBe("47,09");
  expect(dti([])).toBeNull();
});

test("định dạng", () => {
  expect(day("2025-03-20")).toBe("20/03/2025");
  expect(vnd(180000000)).toBe("180.000.000 đ");
});
