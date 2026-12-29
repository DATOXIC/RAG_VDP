variable "region" {
  description = "Vùng đặt hạ tầng. Tài khoản kiểu project (AWS Settings) chỉ tạo được tài nguyên ở đúng vùng AWS đã gán."
  type        = string
  default     = "ap-south-1"
}

variable "alert_email" {
  description = "Email nhận cảnh báo chi phí và sự cố."
  type        = string
}

variable "budget_usd" {
  description = "Các mốc chi phí tháng (USD) sẽ gửi email."
  type        = list(number)
  default     = [20, 50, 100]
}

variable "instance_type" {
  description = "Cần ít nhất 8 GB RAM, kiến trúc x86. Gói miễn phí chỉ cho một số loại, trong đó m7i-flex.large đủ 8 GB."
  type        = string
  default     = "m7i-flex.large"
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_backup_days" {
  description = "Số ngày giữ bản sao lưu. Gói miễn phí có thể chỉ cho phép 1; chạy thật nên để 7."
  type        = number
  default     = 1
}

variable "llm_model" {
  description = "Mã mô hình trên Bedrock. Tiền tố global. nghĩa là AWS có thể xử lý ở vùng khác."
  type        = string
  default     = "openai.gpt-oss-120b-1:0"
}

variable "llm_api" {
  description = "chat cho Qwen và gpt-oss; responses cho GPT-5.x trở lên."
  type        = string
  default     = "chat"
  validation {
    condition     = contains(["responses", "chat"], var.llm_api)
    error_message = "llm_api phải là responses hoặc chat."
  }
}

variable "llm_reasoning" {
  description = "Mức suy luận, chỉ dùng với llm_api = responses: none, low, medium, high, xhigh, max."
  type        = string
  default     = "low"
}

variable "llm_region" {
  description = "Vùng gọi Bedrock, có thể khác vùng đặt máy chủ."
  type        = string
  default     = "ap-south-1"
}

variable "github_repo" {
  description = "Repo GitHub được phép deploy, dạng owner@owner_id/repo@repo_id. Repo tạo sau 15/07/2026 gửi danh tính kèm mã số nên thiếu mã là bị AWS từ chối. Để trống nếu chưa bật CD."
  type        = string
  default     = ""
  validation {
    condition     = var.github_repo == "" || can(regex("^[^/@:*]+@[0-9]+/[^/@:*]+@[0-9]+$", var.github_repo))
    error_message = "github_repo phải có dạng owner@owner_id/repo@repo_id. Xem mã số tại https://api.github.com/repos/<owner>/<repo>."
  }
}

variable "github_branch" {
  description = "Nhánh GitHub được phép mượn quyền deploy lên AWS."
  type        = string
  default     = "main"
}
