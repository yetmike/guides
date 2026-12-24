terraform {
  required_providers {
    random = { source = "hashicorp/random", version = "~> 3.7" }
  }
}

variable "monitoring" {
  default = false
}

resource "random_pet" "app" {}

resource "random_pet" "broken" {}

resource "random_pet" "alerts" {
  lifecycle {
    enabled = var.monitoring
  }
}

output "alerts" {
  value = try(random_pet.alerts.id, "off")
}
