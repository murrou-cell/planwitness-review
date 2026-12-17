resource "aws_instance" "loyalty" {
  ami           = "ami-12c6146b"
  instance_type = "t3.micro"
  tags          = { Name = "shop-loyalty" }
}

resource "aws_ssm_parameter" "points_per_order" {
  name  = "/shop/loyalty/points_per_order"
  type  = "String"
  value = "10"
}
