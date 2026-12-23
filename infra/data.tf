# Mật khẩu DB không nằm trong state: sinh tạm, ghi vào Parameter Store, rồi RDS đọc lại từ đó.
# Đổi mật khẩu: tăng db_password_version, apply, rồi deploy lại.
locals { db_password_version = 1 }

ephemeral "random_password" "db" {
  length  = 40
  special = false # nằm trong URL kết nối
}

resource "aws_ssm_parameter" "db_password" {
  name             = "${local.params}/DB_PASSWORD"
  type             = "SecureString"
  value_wo         = ephemeral.random_password.db.result
  value_wo_version = local.db_password_version
}

ephemeral "aws_ssm_parameter" "db_password" {
  arn = aws_ssm_parameter.db_password.arn
}

resource "aws_db_subnet_group" "main" {
  name       = "finco"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_instance" "main" {
  identifier                 = "finco"
  engine                     = "postgres"
  engine_version             = "17"
  instance_class             = var.db_instance_class
  allocated_storage          = 20
  storage_type               = "gp3"
  storage_encrypted          = true
  db_name                    = "finco"
  username                   = "finco"
  password_wo                = ephemeral.aws_ssm_parameter.db_password.value
  password_wo_version        = local.db_password_version
  db_subnet_group_name       = aws_db_subnet_group.main.name
  vpc_security_group_ids     = [aws_security_group.db.id]
  publicly_accessible        = false
  backup_retention_period    = var.db_backup_days
  auto_minor_version_upgrade = true
  apply_immediately          = true
  # M1 chỉ có dữ liệu mẫu nên cho phép xóa nhanh. Trước khi có dữ liệu thật: đổi cả hai dòng dưới (M3).
  deletion_protection = false
  skip_final_snapshot = true
}

resource "aws_ssm_parameter" "db_host" {
  name  = "${local.params}/DB_HOST"
  type  = "String"
  value = aws_db_instance.main.endpoint
}

resource "aws_sqs_queue" "dead" {
  name                      = "finco-runs-dead"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

# Tin nhắn chỉ đánh thức worker; trạng thái nằm ở PostgreSQL. Vào hàng đợi lỗi khi worker không đọc được DB.
resource "aws_sqs_queue" "runs" {
  name                       = "finco-runs"
  visibility_timeout_seconds = 60
  message_retention_seconds  = 86400
  sqs_managed_sse_enabled    = true
  redrive_policy             = jsonencode({ deadLetterTargetArn = aws_sqs_queue.dead.arn, maxReceiveCount = 10 })
}
