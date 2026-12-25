terraform {
  required_providers {
    random = { source = "hashicorp/random", version = "~> 3.7" }
  }
}

resource "random_password" "db" {
  length = 20
}
