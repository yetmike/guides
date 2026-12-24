terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

variable "regions" {
  default = ["eu-west-1", "eu-central-1", "us-east-1"]
}

provider "aws" {
  alias    = "by_region"
  for_each = toset(var.regions)
  region   = each.key
}

resource "aws_s3_bucket" "logs" {
  for_each = { for r in var.regions : r => "yetmike-logs-${r}" }
  provider = aws.by_region[each.key]
  bucket   = each.value
}
