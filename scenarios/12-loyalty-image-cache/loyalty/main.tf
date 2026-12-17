resource "aws_instance" "loyalty" {
  ami           = "ami-0a1b2c3d4e5f67890"
  instance_type = "t3.micro"
  tags          = { Name = "shop-loyalty" }
}
