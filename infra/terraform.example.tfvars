# Sao chép thành terraform.tfvars rồi sửa. File đó không được commit.
alert_email = "ban@example.com"
# region         = "ap-south-1" # đúng vùng của project trong AWS Settings
# instance_type  = "t3.large"   # chỉ dùng được sau khi nâng lên gói trả phí
# db_backup_days = 7
# db_instance_class = "db.t3.micro" # khi AWS báo db.t4g.micro hết chỗ (InsufficientDBInstanceCapacity)

# Mô hình dự phòng thay cho gpt-oss-120b:
# llm_model = "qwen.qwen3-235b-a22b-2507-v1:0"

# Bật CI/CD deploy từ GitHub Actions (OIDC):
# github_repo = "DATOXIC@182952827/RAG_VDP@1410315434"
