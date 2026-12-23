variable "region" {
  type    = string
  default = "ap-southeast-1"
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
  description = "Cần ít nhất 8 GB RAM, kiến trúc x86."
  type        = string
  default     = "t3.large"
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_backup_days" {
  description = "Số ngày giữ bản sao lưu. Tài khoản gói miễn phí có thể chỉ cho phép 1."
  type        = number
  default     = 7
}

variable "llm_model" {
  type    = string
  default = "openai/gpt-oss-120b"
}
