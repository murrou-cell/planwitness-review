data "terraform_remote_state" "compute" {
  backend = "local"
  config  = { path = "../compute/terraform.tfstate" }
}

resource "aws_ssm_parameter" "api_url" {
  name  = "/shop/orders/api_url"
  type  = "String"
  value = "http://${data.terraform_remote_state.compute.outputs.api_private_ip}:8080"
}

resource "aws_instance" "worker" {
  for_each      = { a = "t3.small", b = "t3.small", c = "t3.small" }
  ami           = "ami-12c6146b"
  instance_type = each.value
  user_data     = <<-EOT
    #!/bin/sh
    mkdir -p /etc/rancher/k3s
    echo 'node-label: ["role=orders-worker"]' > /etc/rancher/k3s/config.yaml
    systemctl enable --now k3s-agent
  EOT
  tags          = { Name = "orders-worker" }
}
