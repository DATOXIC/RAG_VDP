data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

data "aws_iam_policy_document" "assume_ec2" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "app" {
  name               = "finco-app"
  assume_role_policy = data.aws_iam_policy_document.assume_ec2.json
}

# Quản trị qua Session Manager, không mở cổng SSH.
resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.app.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

locals {
  bedrock_model = trimprefix(var.llm_model, "global.")
}

data "aws_iam_policy_document" "app" {
  # Chỉ được gọi đúng mô hình đang cấu hình. Suy luận toàn cầu cần cả hồ sơ suy luận lẫn mô hình ở vùng gọi và ở mọi vùng.
  statement {
    actions = ["bedrock:InvokeModel"]
    resources = [
      "arn:aws:bedrock:${var.llm_region}:${local.account}:inference-profile/global.${local.bedrock_model}",
      "arn:aws:bedrock:${var.llm_region}::foundation-model/${local.bedrock_model}",
      "arn:aws:bedrock:::foundation-model/${local.bedrock_model}",
      "arn:aws:bedrock:${var.llm_region}:${local.account}:project/default",
    ]
  }
  statement {
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:${var.region}:${local.account}:parameter${local.params}/*"]
  }
  statement {
    actions   = ["sqs:SendMessage", "sqs:ReceiveMessage", "sqs:DeleteMessage"]
    resources = [aws_sqs_queue.runs.arn]
  }
  statement {
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }
  statement {
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
    resources = [for r in aws_ecr_repository.images : r.arn]
  }
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.app.arn}:*"]
  }
  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.ops.arn}/deploy/*"]
  }
  # Không có quyền xóa: tệp đã thay hoặc gỡ vẫn được giữ để đối chiếu.
  statement {
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.docs.arn}/applications/*"]
  }
}

resource "aws_iam_role_policy" "app" {
  role   = aws_iam_role.app.id
  policy = data.aws_iam_policy_document.app.json
}

resource "aws_iam_instance_profile" "app" {
  name = "finco-app"
  role = aws_iam_role.app.name
}

resource "aws_instance" "app" {
  ami                    = data.aws_ssm_parameter.ubuntu.insecure_value
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.app.id]
  iam_instance_profile   = aws_iam_instance_profile.app.name
  user_data = templatefile("${path.module}/files/user_data.sh", {
    region = var.region, registry = local.registry, param_prefix = local.params
  })
  root_block_device {
    volume_type = "gp3"
    volume_size = 40
    encrypted   = true
  }
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 2 # container cần lấy quyền của máy để gọi SQS
  }
  tags       = { Name = "finco-app" }
  depends_on = [aws_route_table_association.public]
  lifecycle { ignore_changes = [ami, user_data] } # bản Ubuntu mới không được tự ý thay máy đang chạy
}

resource "aws_eip" "app" {
  domain     = "vpc"
  depends_on = [aws_internet_gateway.main]
}

resource "aws_eip_association" "app" {
  instance_id   = aws_instance.app.id
  allocation_id = aws_eip.app.id
}

resource "aws_ssm_parameter" "app_env" {
  name = "${local.params}/APP_ENV"
  type = "SecureString"
  value = join("\n", [for k, v in {
    LOG_GROUP            = aws_cloudwatch_log_group.app.name
    SQS_QUEUE_URL        = aws_sqs_queue.runs.url
    FINCO_DOCS_BUCKET    = aws_s3_bucket.docs.bucket
    ORIGIN_SECRET        = random_password.origin.result
    COGNITO_REGION       = var.region
    COGNITO_USER_POOL_ID = aws_cognito_user_pool.main.id
    COGNITO_CLIENT_ID    = aws_cognito_user_pool_client.web.id
    COGNITO_DOMAIN       = local.login_domain
    LLM_PROVIDER         = "bedrock"
    LLM_API              = var.llm_api
    LLM_MODEL            = var.llm_model
    LLM_REASONING        = var.llm_reasoning
    LLM_TIMEOUT          = "120"
    BEDROCK_REGION       = var.llm_region
    LLM_MAX_DAILY_WAIT   = "0"
    RETRIEVAL_MODE       = "hybrid"
    FINCO_CRITIC         = "0"
  } : "${k}=${v}"])
}
