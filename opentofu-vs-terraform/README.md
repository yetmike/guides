# OpenTofu vs Terraform

Companion files for the video **OpenTofu vs Terraform: 12 differences, and how to migrate**.
Four tiny projects. Each one shows an OpenTofu-only feature in both tools, and `migrate/` is the migration from the end of the video.
They use only the `random` provider, plus `aws` for `validate` in `foreach/`. No cloud account is needed and nothing outside the folder gets created.

| Folder | What it shows |
|---|---|
| [`steps/migrate`](steps/migrate/main.tf) | a Terraform project (one `random_password`), migrated to OpenTofu: `tofu init`, `tofu plan` says "No changes", `tofu apply` |
| [`steps/encrypt`](steps/encrypt/) | the password in plain text in a Terraform state, then OpenTofu state encryption (PBKDF2 passphrase + AES-GCM) |
| [`steps/foreach`](steps/foreach/main.tf) | `for_each` on a provider block: one `aws` provider per region (`validate` only, no credentials) |
| [`steps/flags`](steps/flags/main.tf) | `-exclude` and the `enabled` lifecycle argument |

## Needs

- [tenv](https://github.com/tofuutils/tenv) to install both tools side by side (`brew install tenv`, or `mise use aqua:tofuutils/tenv`).
- Tested with tenv 4.16.9, Terraform 1.17.3 and OpenTofu 1.13.13 (Linux arm64 and macOS arm64).

```sh
tenv tf install 1.17.3
tenv tofu install 1.13.13
git clone https://github.com/yetmike/guides && cd guides/opentofu-vs-terraform/steps
```

Work on a copy if you want to run it twice: `cp -R steps /tmp/otf && cd /tmp/otf`.

## Migrate (the end of the video)

```sh
cd migrate
terraform init && terraform apply -auto-approve      # a normal Terraform project with a state
cp terraform.tfstate terraform.tfstate.pre-tofu      # step zero: the backup
tenv tofu use 1.13.13 -w                             # writes .opentofu-version
tofu init                                            # same provider versions, lock file now points to registry.opentofu.org
tofu plan                                            # must say: No changes. Your infrastructure matches the configuration.
tofu apply                                           # 0 added, 0 changed, 0 destroyed
grep terraform_version terraform.tfstate             # "1.13.13"
```

Roll back: copy `terraform.tfstate.pre-tofu` back to `terraform.tfstate`, restore the old `.terraform.lock.hcl` from git, then `terraform init && terraform plan`.

Your `.tf` files and `terraform.tfstate` keep their names. Do not enable encryption until nobody needs Terraform to read the state.

## State encryption

```sh
cd encrypt
terraform init && terraform apply -auto-approve
grep -o '"result": "[^"]*"' terraform.tfstate       # the password, in plain text
mv encryption.tf.off encryption.tf
export TF_VAR_passphrase=correct-horse-battery-staple   # a demo passphrase; use a KMS key provider for real state
tofu init && tofu apply -auto-approve
head -c 230 terraform.tfstate; echo                  # {"serial":...,"meta":{"key_provider.pbkdf2.main":...},"encrypted_data":"...
grep -c '"result"' terraform.tfstate                 # 0
terraform plan                                       # Error: Unsupported block type ... encryption
```

The `unencrypted` method with `fallback` lets OpenTofu read the old plain state once and write it back encrypted.
Without `TF_VAR_passphrase` OpenTofu cannot read the state any more: keep the passphrase.

## Provider for_each

```sh
cd foreach
tofu init && tofu validate        # Success! The configuration is valid.
terraform init                    # Error: Reserved argument name in provider block ("for_each" is reserved ...)
```

The buckets use a different `for_each` expression than the provider on purpose. If both use the same set, OpenTofu warns:
removing a region later would remove the provider before the bucket that needs it. Give the provider a set at least as big as the resources'.

## -exclude and enabled

```sh
cd flags
tofu init
tofu plan -exclude=random_pet.broken          # plans random_pet.app only
terraform plan -exclude=random_pet.broken     # flag provided but not defined: -exclude
tofu plan                                     # alerts = "off": the disabled resource is null
tofu plan -var monitoring=true                # random_pet.alerts will be created
terraform init; terraform validate            # An argument named "enabled" is not expected here.
```

`enabled` sits in the `lifecycle` block (OpenTofu 1.11+). You use the resource without an index (`random_pet.alerts.id`), and when it is off the value is null, so wrap outputs in `try()`.

## Terraform-only features

The video also covers features only Terraform has (action blocks, `terraform query` and list resources, Stacks, policy checks with `-policies`,
import blocks inside modules, `-minimal-refresh`). They need a cloud account or HCP Terraform, so they are not in this folder.
The official docs: https://developer.hashicorp.com/terraform/language/invoke-actions and https://developer.hashicorp.com/terraform/cli/commands/query
