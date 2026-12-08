# Examples

The examples are pre-tested with BIG-IP v21.1 and demonstrate how to achieve goals by combining the module(s) with
other Google Cloud resources.

| | Google NLB ingress | Protocol Forwarding | Internet egress required to provision |
| - | - | - | - |
| [active-standby-nlb]</br>[active-standby-nlb-byol] | Yes | | Yes, to download extensions |
| [scale-out-nlb] | Yes | | Yes, to download extensions |
| [stateful-manual] | | | No |
| [stateful-cfe] | | Yes | Yes, to download extensions |
| [stateful-minimal] | | | Yes, to download extensions |

* [active-standby-nlb]
  Provisions an active-standby HA pair of BIG-IP VEs with a Google Cloud External Network Load Balancer providing a
  public VIP
* [scale-out-nlb]
  Provisions an active-active HA pair of BIG-IP VEs as a Compute Engine Managed Instance Group, with a Google Cloud
  Network Load Balancer providing a public VIP
* [active-standby-nlb-byol]
  Also provisions an active-standby HA pair of BIG-IP VEs with NLB, but with static license keys and BYOL image

> If you have a suggestion for an additional example, open a **Feature Request** and we'll look into it.

## Pay-as-you-go (PAYG) vs. Bring-your-own-license (BYOL)

Almost all the examples here use PAYG marketplace images as the source for BIG-IP VE instances. This has the advantage
of allowing the examples to focus on the outcome, not the mechanics around provisioning BIG-IP VEs with valid license
keys. The exception is [active-standby-nlb-byol], which deliberately shows one way to assign license keys to individual
VE instances while still using a common deployment script.

> [!NOTE]
> F5 does not recommend beginning your *stateless scale-out* deployment journey with static license keys and BYOL images
> as Google Cloud's Managed Instance Group will create and destroy instances as needed, which can lead to license keys
> being designated as **assigned** despite the instance having been destroyed.

However, if it fits your deployment scenario better, almost every *stateful active-standby or active-active* example can
be converted from PAYG to BYOL with license keys with a minimum set of changes:

1. Terraform changes
   1. Change the `image` from a PAYG source to a BYOL source
   1. Add license keys to per-instance *metadata* using the `instances` variable

1. Runtime-init configuration changes
   1. Retrieve the license key from instance metadata as a runtime-
   1. Modify the Declarative Onboarding section of `runtime-init-conf.yaml` to use the license key from metadata

For example, the functional changes between [active-standby-nlb] and [active-standby-nlb-byol] examples is shown below:

<!-- markdownlint-disable spell-checker: disable -->
```diff
--- examples/active-standby-nlb/main.tf 2026-12-07 11:33:47.345317340 -0800
+++ examples/active-standby-nlb-byol/main.tf    2026-12-07 11:32:49.971698876 -0800
@@ -99,17 +99,31 @@
   ]
 }

+
 # This will create a BIG-IP HA pair with required firewall rules for DSC.
 module "bigip_ha" {
   source     = "git::https://github.com/f5devcentral/terraform-google-f5-bigip-ha?ref=v0.2.3" # x-release-please-version
   project_id = var.project_id
   prefix     = var.name
+
+  # Provide per-instance metadata so that a single registration key goes to each BIG-IP VE instance.
+  # NOTE: The instances variable can also be used to override naming, assign Alias IPs as secondary IPs, etc., but for
+  # this example it will stick to the same naming convention and just add license key.
+  instances = { for i in range(0, 2) : format("%s-%02d", var.name, i + 1) => {
+    metadata = {
+      bigip_license_key = var.license_keys[i]
+    }
+  } }
+
+  # Use a bring-your-own-license (BYOL) image; the BIG-IP will be inactive until the license is applied by runtime-init.
+  image = "projects/f5-7626-networks-public/global/images/f5-bigip-21-1-0-4-0-19-3-byol-all-modules-2boot-loc-1112183658"
+
   # For consistent and predictable naming, it is important to set the common DNS domain name to use with instances; for
   # example 'your-domain.com'. Instances will be given the host name "{prefix}-0n.{host_domain}".
   # NOTE: BIG-IP hostnames have a limit of 65 characters.
   host_domain     = "example.com"
   description     = <<-EOD
-  An example BIG-IP active-standby HA deployment for active-standby-nlb scenario.
+  An example BIG-IP active-standby HA deployment for active-standby-nlb-byol scenario.
   EOD
   service_account = google_service_account.sa.email
   interfaces      = var.interfaces
```
<!-- markdownlint-enable -->

[active-standby-nlb]: ./active-standby-nlb/
[active-standby-nlb-byol]: ./active-standby-nlb-byol/
[scale-out-nlb]: ./scale-out-nlb/
