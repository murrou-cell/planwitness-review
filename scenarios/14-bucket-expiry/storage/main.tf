resource "aws_s3_bucket" "receipts" {
  bucket = "shop-receipts"
}

resource "aws_iam_role" "api" {
  name = "shop-api-instance"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "receipts" {
  name = "shop-receipts"
  role = aws_iam_role.api.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = ["s3:PutObject"], Resource = "${aws_s3_bucket.receipts.arn}/*" }]
  })
}

resource "aws_iam_instance_profile" "api" {
  name = "shop-api"
  role = aws_iam_role.api.name
}

output "api_instance_profile" {
  value = aws_iam_instance_profile.api.name
}

resource "aws_s3_bucket_lifecycle_configuration" "receipts" {
  bucket = aws_s3_bucket.receipts.id

  rule {
    id     = "expire"
    status = "Enabled"
    filter {}
    expiration {
      days = 30
    }
  }
}
