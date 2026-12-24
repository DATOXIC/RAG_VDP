resource "aws_cloudwatch_log_group" "app" {
  name              = "/finco/app"
  retention_in_days = 30
}

resource "aws_budgets_budget" "monthly" {
  name         = "finco-monthly"
  budget_type  = "COST"
  limit_amount = tostring(max(var.budget_usd...))
  limit_unit   = "USD"
  time_unit    = "MONTHLY"
  # Tính tiền trước khi trừ credit. Mặc định AWS trừ credit trước nên cảnh báo sẽ im lặng cho tới lúc hết credit.
  cost_types {
    include_credit = false
    include_refund = false
  }
  dynamic "notification" {
    for_each = var.budget_usd
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "ABSOLUTE_VALUE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.alert_email]
    }
  }
}

resource "aws_sns_topic" "alerts" {
  name = "finco-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_cloudwatch_metric_alarm" "dead_letters" {
  alarm_name          = "finco-dead-letters"
  alarm_description   = "Worker khong doc duoc hang doi hoac DB."
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = aws_sqs_queue.dead.name }
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "instance" {
  alarm_name          = "finco-instance-check"
  alarm_description   = "May EC2 khong qua duoc kiem tra trang thai."
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed"
  dimensions          = { InstanceId = aws_instance.app.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching" # tắt máy để tiết kiệm không phải là sự cố
  alarm_actions       = [aws_sns_topic.alerts.arn]
}
