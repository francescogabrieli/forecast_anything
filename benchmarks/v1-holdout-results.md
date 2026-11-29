# V1 holdout results

Single evaluation of the final holdout under [the pre-registered protocol](v1-holdout-protocol.md) (SHA-256 `9589a95744ebdb20b3a0c72b1c2d81f7703ab70bf715ee5034c541cfd329a55b`). Commit `98cab41bb1677000f618e70cd41e6e8ed4c1d0fa`.

Primary criterion (MASE ratio ≤ 1.01, CRPS ratio ≤ 1.05 in every domain): **passed**.

| Domain | Horizon | Automatic | Reference | MASE ratio | CRPS ratio | Result |
| --- | ---: | --- | --- | ---: | ---: | --- |
| energy | 24 | `timestral_123m` | `timestral_123m` | 1.0000 | 1.0000 | pass |
| macro | 14 | `timestral_123m` | `timestral_28m` | 1.0010 | 0.9998 | pass |
| retail | 28 | `timestral_123m` | `timestral_123m` | 1.0000 | 1.0000 | pass |
| web_traffic | 7 | `timestral_123m` | `timestral_123m` | 1.0000 | 1.0000 | pass |

## Descriptive results

Not used for any decision. MASE and CRPS are averaged per series, then per domain.

| Domain | Provider | MASE | CRPS | Coverage 80% | Series | Origins |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| energy | `autoarima` | 0.9757 | n/a | n/a | 1 | 48 |
| energy | `ets` | 0.9608 | n/a | n/a | 1 | 48 |
| energy | `seasonal_naive` | 1.1615 | n/a | n/a | 1 | 48 |
| energy | `theta` | 1.0172 | n/a | n/a | 1 | 48 |
| energy | `timestral_123m` | 0.8902 | 0.0387 | 0.786 | 1 | 48 |
| energy | `timestral_28m` | 0.9110 | 0.0395 | 0.784 | 1 | 48 |
| macro | `autoarima` | 0.8721 | n/a | n/a | 200 | 400 |
| macro | `ets` | 0.8782 | n/a | n/a | 200 | 400 |
| macro | `seasonal_naive` | 1.0577 | n/a | n/a | 200 | 400 |
| macro | `theta` | 0.8714 | n/a | n/a | 200 | 400 |
| macro | `timestral_123m` | 0.8579 | 56.0347 | 0.833 | 200 | 400 |
| macro | `timestral_28m` | 0.8570 | 56.0476 | 0.833 | 200 | 400 |
| retail | `autoarima` | 0.9035 | n/a | n/a | 33 | 924 |
| retail | `ets` | 1.0199 | n/a | n/a | 33 | 924 |
| retail | `seasonal_naive` | 1.2077 | n/a | n/a | 33 | 924 |
| retail | `theta` | 1.0385 | n/a | n/a | 33 | 924 |
| retail | `timestral_123m` | 0.6847 | 310.3616 | 0.841 | 33 | 924 |
| retail | `timestral_28m` | 0.7343 | 337.2902 | 0.811 | 33 | 924 |
| web_traffic | `autoarima` | 0.5590 | n/a | n/a | 1 | 11 |
| web_traffic | `ets` | 0.6127 | n/a | n/a | 1 | 11 |
| web_traffic | `seasonal_naive` | 0.6699 | n/a | n/a | 1 | 11 |
| web_traffic | `theta` | 0.7682 | n/a | n/a | 1 | 11 |
| web_traffic | `timestral_123m` | 0.4977 | 2365638.4598 | 0.831 | 1 | 11 |
| web_traffic | `timestral_28m` | 0.5614 | 2581497.1888 | 0.818 | 1 | 11 |

Timestral 123M against each comparator: relative MASE, paired bootstrap 95% interval of the relative improvement, and Holm-adjusted Diebold-Mariano p-value.

| Domain | Comparator | Relative MASE | 95% interval | Holm p |
| --- | --- | ---: | --- | ---: |
| energy | `seasonal_naive` | 0.7664 | 0.2043 to 0.3376 | 0.000 |
| energy | `ets` | 0.9265 | 0.0296 to 0.1110 | 0.001 |
| energy | `theta` | 0.8752 | 0.0878 to 0.1683 | 0.000 |
| energy | `autoarima` | 0.9123 | 0.0512 to 0.1202 | 0.000 |
| macro | `seasonal_naive` | 0.8111 | 0.1397 to 0.2841 | 0.001 |
| macro | `ets` | 0.9768 | 0.0088 to 0.0335 | 0.159 |
| macro | `theta` | 0.9845 | 0.0032 to 0.0253 | 0.892 |
| macro | `autoarima` | 0.9837 | 0.0010 to 0.0298 | 0.892 |
| retail | `seasonal_naive` | 0.5670 | 0.4733 to 0.5764 | 0.000 |
| retail | `ets` | 0.6713 | 0.2639 to 0.4136 | 0.000 |
| retail | `theta` | 0.6593 | 0.2838 to 0.4299 | 0.000 |
| retail | `autoarima` | 0.7578 | 0.1754 to 0.2676 | 0.000 |
| web_traffic | `seasonal_naive` | 0.7430 | 0.0345 to 0.3120 | 0.045 |
| web_traffic | `ets` | 0.8122 | 0.0008 to 0.2487 | 0.138 |
| web_traffic | `theta` | 0.6478 | 0.1130 to 0.4060 | 0.001 |
| web_traffic | `autoarima` | 0.8904 | -0.0131 to 0.1317 | 0.138 |

These numbers describe these frozen origins only. They do not establish accuracy on other data.
## Run notes

- **Evaluated origins.** Retail, macro and web traffic used every planned final origin (924, 400 and 11 series-origins). On energy, 48 of the 77 planned origins were complete cases. The other 29 were excluded by the same complete-case rule as in development: 7 have missing values in their target window, and 22 have a gap in the history before the origin (the reactive-power series has measurement interruptions).
- **First attempt.** A first run, from commit `ac845fc`, stopped at its first job: the shared forecast checkpoint refused to store a final-partition row. No forecast was stored and no score was computed. Commit `98cab41` let only this runner store final rows, without changing the protocol, providers, data or scoring. The evaluation above is the complete run from that commit. The first attempt's directory is kept locally for audit.
- **Reading the bootstrap columns.** The interval is that of the relative MASE improvement of Timestral 123M over the comparator, so an interval above zero favours Timestral. The relative MASE below 1 says the same in ratio form.
- **Raw-unit CRPS.** CRPS is in the raw units of each domain: pieces for retail, page views for web traffic. Only ratios within a domain are meaningful.
