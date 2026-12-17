terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

variable "aws_endpoint" {
  type    = string
  default = "http://127.0.0.1:5000"
}

# Fake credentials and a local endpoint: this demo never talks to real AWS.
provider "aws" {
  region                      = "eu-central-1"
  access_key                  = "test"
  secret_key                  = "test"
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true

  endpoints {
    ec2 = var.aws_endpoint
    rds = var.aws_endpoint
    ssm = var.aws_endpoint
    sts = var.aws_endpoint
  }
}
