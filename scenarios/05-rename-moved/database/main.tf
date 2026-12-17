data "terraform_remote_state" "network" {
  backend = "local"
  config  = { path = "../network/terraform.tfstate" }
}

resource "aws_db_subnet_group" "orders" {
  name       = "shop-orders"
  subnet_ids = data.terraform_remote_state.network.outputs.db_subnet_ids
}

resource "aws_db_instance" "primary" {
  identifier           = "shop-orders"
  engine               = "postgres"
  instance_class       = "db.t3.micro"
  allocated_storage    = 20
  username             = "shop"
  password             = "mock-only-password"
  db_subnet_group_name = aws_db_subnet_group.orders.name
  storage_encrypted    = false
  skip_final_snapshot  = true
}

moved {
  from = aws_db_instance.orders
  to   = aws_db_instance.primary
}

output "db_address" {
  value = aws_db_instance.primary.address
}
