data "terraform_remote_state" "network" {
  backend = "local"
  config  = { path = "../network/terraform.tfstate" }
}

resource "aws_db_subnet_group" "orders" {
  name       = "shop-orders"
  tags       = { Team = "shop" }
  subnet_ids = data.terraform_remote_state.network.outputs.db_subnet_ids
}

resource "aws_db_instance" "orders" {
  identifier           = "shop-orders"
  engine               = "postgres"
  instance_class       = "db.t3.small"
  allocated_storage    = 20
  username             = "shop"
  password             = "mock-only-password"
  db_subnet_group_name = aws_db_subnet_group.orders.name
  storage_encrypted    = false
  skip_final_snapshot  = true
  apply_immediately    = true
}

output "db_address" {
  value = aws_db_instance.orders.address
}
