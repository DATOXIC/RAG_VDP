terraform {
  required_version = ">= 1.11"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 6.0" }
    random = { source = "hashicorp/random", version = "~> 3.7" }
  }
}

provider "aws" {
  region = var.region
  default_tags { tags = { Project = "finco", ManagedBy = "terraform" } }
}

data "aws_caller_identity" "me" {}

locals {
  account  = data.aws_caller_identity.me.account_id
  registry = "${local.account}.dkr.ecr.${var.region}.amazonaws.com"
  params   = "/finco/prod"
}
