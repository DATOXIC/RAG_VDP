# Cấu hình deploy chung (không chứa bí mật) để GitHub Actions hoặc thành viên khác deploy mà không cần terraform.tfstate.
resource "aws_ssm_parameter" "deploy_config" {
  name = "${local.params}/DEPLOY_CONFIG"
  type = "String"
  value = jsonencode({
    url             = "https://${aws_cloudfront_distribution.web.domain_name}"
    region          = var.region
    web_bucket      = aws_s3_bucket.web.bucket
    ops_bucket      = aws_s3_bucket.ops.bucket
    distribution_id = aws_cloudfront_distribution.web.id
    instance_id     = aws_instance.app.id
    build_project   = aws_codebuild_project.images.name
  })
}

# Quyền OIDC cho GitHub Actions: chỉ tạo khi đặt github_repo trong terraform.tfvars.
resource "aws_iam_openid_connect_provider" "github" {
  count          = var.github_repo != "" ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "assume_github" {
  count = var.github_repo != "" ? 1 : 0
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github[0].arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_repo}:ref:refs/heads/${var.github_branch}"]
    }
  }
}

resource "aws_iam_role" "github_deploy" {
  count              = var.github_repo != "" ? 1 : 0
  name               = "finco-github-deploy"
  assume_role_policy = data.aws_iam_policy_document.assume_github[0].json
}

data "aws_iam_policy_document" "github_deploy" {
  count = var.github_repo != "" ? 1 : 0
  statement {
    actions   = ["ssm:GetParameter"]
    resources = [aws_ssm_parameter.deploy_config.arn]
  }
  statement {
    actions = ["s3:PutObject"]
    resources = [
      "${aws_s3_bucket.ops.arn}/source.zip",
      "${aws_s3_bucket.ops.arn}/deploy/*",
      "${aws_s3_bucket.web.arn}/*",
    ]
  }
  statement {
    actions   = ["codebuild:StartBuild", "codebuild:BatchGetBuilds"]
    resources = [aws_codebuild_project.images.arn]
  }
  statement {
    actions   = ["ecr:DescribeImages"]
    resources = [for r in aws_ecr_repository.images : r.arn]
  }
  statement {
    actions = ["ssm:SendCommand"]
    resources = [
      "arn:aws:ssm:${var.region}::document/AWS-RunShellScript",
      aws_instance.app.arn,
    ]
  }
  statement {
    actions   = ["ssm:GetCommandInvocation"]
    resources = ["*"]
  }
  statement {
    actions   = ["ec2:DescribeInstances"] # AWS không cho giới hạn quyền này theo từng máy
    resources = ["*"]
  }
  statement {
    actions   = ["cloudfront:CreateInvalidation"]
    resources = [aws_cloudfront_distribution.web.arn]
  }
}

resource "aws_iam_role_policy" "github_deploy" {
  count  = var.github_repo != "" ? 1 : 0
  role   = aws_iam_role.github_deploy[0].id
  policy = data.aws_iam_policy_document.github_deploy[0].json
}
