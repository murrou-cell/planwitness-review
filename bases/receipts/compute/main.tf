data "terraform_remote_state" "network" {
  backend = "local"
  config  = { path = "../network/terraform.tfstate" }
}

data "terraform_remote_state" "database" {
  backend = "local"
  config  = { path = "../database/terraform.tfstate" }
}

data "terraform_remote_state" "storage" {
  backend = "local"
  config  = { path = "../storage/terraform.tfstate" }
}

resource "aws_instance" "api" {
  ami                    = "ami-12c6146b"
  iam_instance_profile   = data.terraform_remote_state.storage.outputs.api_instance_profile
  instance_type          = "t3.small"
  subnet_id              = data.terraform_remote_state.network.outputs.app_subnet_id
  vpc_security_group_ids = [data.terraform_remote_state.network.outputs.app_security_group_id]
  user_data              = "DB_HOST=${data.terraform_remote_state.database.outputs.db_address}"
  tags                   = { Name = "shop-api" }
}

resource "aws_ssm_parameter" "db_host" {
  name  = "/shop/api/db_host"
  type  = "String"
  value = data.terraform_remote_state.database.outputs.db_address
}

output "api_private_ip" {
  value = aws_instance.api.private_ip
}
