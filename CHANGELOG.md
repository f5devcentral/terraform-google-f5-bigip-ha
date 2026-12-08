# Changelog

## [0.3.0](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/compare/v0.2.3...v0.3.0) (2026-12-08)


### ⚠ BREAKING CHANGES

* Existing deployments using stateless module will need to be modified to use the scale-out module.

### Features

* Add flag to disable firewall rule creation ([c4a675d](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/c4a675dc607b46c55c9e1c33f73ca2c89ea28fec))
* Prefer scale-out and active-standby naming ([0adfc19](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/0adfc1958a8d0a5e7de5fa3f92d2ae1a982d9884))


### Bug Fixes

* Fix alias IP bug with manual interfaces ([3effc7b](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/3effc7b854cbd56c314911cd294928e64edc33bb))
* Update BIG-IP BYOL with NLB to v21.1.0 ([6c31542](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/6c31542fe6705f21ee42b30547b572c7ce8ad28a))
* Update default BIG-IP version to latest v21.1 ([ca29127](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/ca291270ebb66521e4c6c036d038590d5d5e36b0))

## [0.2.3](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/compare/v0.2.2...v0.2.3) (2026-05-01)


### Bug Fixes

* Add management firewall rule to examples ([439dac9](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/439dac95e1cc5e5de45696632e3bcc3aac092565))
* **deps:** Update python dependencies ([d543b89](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/d543b89a1c8af2bb4f5f88022c3e0d65f3554c14))
* Download BIG-IP runtime-init from F5 CDN ([e0cc1fb](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/e0cc1fbf39d45fe90d1727a71c704649393a2708))

## [0.2.2](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/compare/v0.2.1...v0.2.2) (2026-04-14)


### Bug Fixes

* Added examples for active-standby HA with NLB` ([635519f](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/635519fd95a1e7664ccc0723e933478942bed81e))

## [0.2.1](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/compare/v0.2.0...v0.2.1) (2026-04-14)


### Bug Fixes

* Reference tag v0.2.1 in stateless-nlb/main.tf ([871b649](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/871b64949c9579e4f9dc1aa51e82200b9bd4462d))
* Use v0.2.0 in stateless-nlb/main.tf ([3a2fc4d](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/3a2fc4d58cd072030a68db3cd15faa03dd585c6c))

## [0.2.0](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/compare/v0.1.0...v0.2.0) (2026-04-14)


### Features

* Add flags for restricted environments ([89f2a7d](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/89f2a7dae7928fae88dcd8ec8a04bfbae01c2578))
* Refactored stateful and stateless modules ([7aea963](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/7aea9637ef9d4bbfd25f9452e674efd2f9abf799))
* Rewrite of module to be consistent ([a7318c2](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/a7318c25a1b7637bb7819650cce107e06c206d42))
* Update HA module to wrap latest F5. ([069b4fe](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/069b4feef6febf927b01edef18db8928f5a3b40d))


### Bug Fixes

* Add example for NLB + MIG (stateless) ([ef685db](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/ef685dbfae174f1785c751fc0577a048665b5d0f))
* Add outputs for zonal resources, private IPs ([ab1eec5](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/ab1eec5e506febcdd2de267e1a72e0e11ce7a5f5))
* Post-testing fixes for modules, updated docs ([40223a1](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/40223a1e2e67356df1d143a7cc599cfdefc4670b))
* Stateless MIG accepts named_ports param ([eeac40a](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/eeac40a8037f71de6b063ad91a76fba04af96cc8))

## 0.1.0 (2024-01-25)


### Bug Fixes

* Remove CFE role from this repo ([0ca2123](https://github.com/f5devcentral/terraform-google-f5-bigip-ha/commit/0ca212330a9eacdac4d8959d253572b5e7b4cdb5))
