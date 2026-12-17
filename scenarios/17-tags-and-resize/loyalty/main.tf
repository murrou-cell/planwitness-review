resource "aws_instance" "loyalty" {
  ami           = "ami-12c6146b"
  instance_type = "t3.micro"
  tags          = { Name = "shop-loyalty", Team = "shop" }
}
