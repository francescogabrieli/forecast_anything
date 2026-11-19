# Phase1c — riepilogo numerico R2

Manifest SHA-256: `716c4754f8133dba7156d15e884cfbacdc76767077013b9b8d461617a8bbb5ef`  
Split SHA-256: `678cbcd08994b2243c873d17639dc856e7a6f1e4c51c51a205deb1d63d1e195b`  
Proiezione stabile 1/2 SHA-256: `3cedd9d3c3a2399eea5ddb12a3bd4fe375617b732659317fab65276497cb3064`  
Repliche: 1/2  
Holdout forecasts / score rows: 0 / 0  
Partizioni valutate: exploration, selection

## Origini di validazione

| Dominio | Serie | Coppie serie-origine | Origini/serie | Stato GIFT |
| --- | ---: | ---: | ---: | --- |
| M5 | 33 | 1716 | 52 | — |
| energia | 2 | 170 | 85 | — |
| Wikipedia | 1 | 52 | 52 | — |
| M4 Daily | 200 | 2400 | 12 | — |
| car_parts_with_missing | 12 | 36 | 3 | indicativo |
| hospital | 12 | 36 | 3 | indicativo |
| jena_weather | 12 | 36 | 3 | indicativo |
| m4_hourly | 12 | 24 | 2 | indicativo |
| saugeenday | 1 | 3 | 3 | indicativo |
| solar | 12 | 36 | 3 | indicativo |
| us_births | 1 | 3 | 3 | indicativo |

## MASE

| dominio | serie | origini/serie | SN | T28 | T123 | ETS | Theta | ARIMA | Ens-stat | Ens+28 | Ens+123 | Resid+28 | Resid+123 | ACI+28 | ACI+123 | Auto |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M5 | 33 | 52 | 1.2196 | 0.8331 | 0.8001 | 1.0254 | 1.0467 | 0.9925 | 0.9833 | 0.8469 | 0.8082 | 0.8469 | 0.8082 | 0.8469 | 0.8082 | 0.8331 |
| energia | 2 | 85 | 1.0182 | 0.7303 | 0.7298 | 0.8039 | 0.9144 | 0.8685 | 0.8168 | 0.7654 | 0.7634 | 0.7654 | 0.7634 | 0.7654 | 0.7634 | 0.7303 |
| Wikipedia | 1 | 52 | 0.8034 | 0.6081 | 0.5823 | 0.7734 | 0.9821 | 0.7024 | 0.7453 | 0.6434 | 0.6036 | 0.6434 | 0.6036 | 0.6434 | 0.6036 | 0.6081 |
| M4 Daily | 200 | 12 | 1.2214 | 0.9881 | 0.9797 | 0.9958 | 0.9937 | 0.9958 | 0.9936 | 0.9926 | 0.9916 | 0.9926 | 0.9916 | 0.9926 | 0.9916 | 0.9881 |
| car_parts_with_missing | 12 | 3 | 0.7343 | 0.5974 | 0.6031 | 1.2089 | 0.8443 | 0.6782 | 0.6724 | 0.5974 | 0.6031 | 0.5974 | 0.6031 | 0.5974 | 0.6031 | 0.5974 |
| hospital | 12 | 3 | 0.7183 | 0.5640 | 0.5538 | 0.5695 | 0.6039 | 0.7139 | 0.5749 | 0.5640 | 0.5538 | 0.5640 | 0.5538 | 0.5640 | 0.5538 | 0.5640 |
| jena_weather | 12 | 3 | 0.4573 | 0.3556 | 0.3596 | 0.4533 | 0.7569 | 30.4752 | 0.4409 | 0.3556 | 0.3596 | 0.3556 | 0.3596 | 0.3556 | 0.3596 | 0.3556 |
| m4_hourly | 12 | 2 | 0.9847 | 0.5185 | 0.5004 | 0.9530 | 1.2003 | 0.5700 | 0.8549 | 0.5185 | 0.5004 | 0.5185 | 0.5004 | 0.5185 | 0.5004 | 0.5185 |
| saugeenday | 1 | 3 | 2.3848 | 1.4680 | 1.4378 | 1.8623 | 1.8685 | 1.5613 | 1.8593 | 1.4680 | 1.4378 | 1.4680 | 1.4378 | 1.4680 | 1.4378 | 1.4680 |
| solar | 12 | 3 | 1.1635 | 1.0241 | 1.0175 | 1.3211 | 1.4192 | 1.0414 | 1.1493 | 1.0241 | 1.0175 | 1.0241 | 1.0175 | 1.0241 | 1.0175 | 1.0241 |
| us_births | 1 | 3 | 1.7767 | 1.0182 | 0.7690 | 1.1912 | 1.8610 | 1.6922 | 1.4154 | 1.0182 | 0.7690 | 1.0182 | 0.7690 | 1.0182 | 0.7690 | 1.0182 |

## sMAPE

| dominio | serie | origini/serie | SN | T28 | T123 | ETS | Theta | ARIMA | Ens-stat | Ens+28 | Ens+123 | Resid+28 | Resid+123 | ACI+28 | ACI+123 | Auto |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M5 | 33 | 52 | 14.131 | 9.386 | 9.027 | 11.776 | 11.927 | 11.256 | 11.200 | 9.558 | 9.122 | 9.558 | 9.122 | 9.558 | 9.122 | 9.386 |
| energia | 2 | 85 | 47.378 | 36.143 | 35.945 | 40.749 | 49.921 | 44.677 | 41.418 | 38.171 | 38.078 | 38.171 | 38.078 | 38.171 | 38.078 | 36.143 |
| Wikipedia | 1 | 52 | 2.249 | 1.703 | 1.632 | 2.167 | 2.761 | 1.972 | 2.087 | 1.800 | 1.691 | 1.800 | 1.691 | 1.800 | 1.691 | 1.703 |
| M4 Daily | 200 | 12 | 3.026 | 2.448 | 2.428 | 2.465 | 2.460 | 2.466 | 2.460 | 2.458 | 2.456 | 2.458 | 2.456 | 2.458 | 2.456 | 2.448 |
| car_parts_with_missing | 12 | 3 | 62.832 | 128.125 | 140.984 | 177.041 | 179.428 | 137.130 | 172.379 | 128.125 | 140.984 | 128.125 | 140.984 | 128.125 | 140.984 | 128.125 |
| hospital | 12 | 3 | 20.297 | 16.109 | 15.880 | 16.229 | 16.437 | 19.474 | 15.911 | 16.109 | 15.880 | 16.109 | 15.880 | 16.109 | 15.880 | 16.109 |
| jena_weather | 12 | 3 | 26.372 | 39.320 | 50.678 | 71.933 | 79.450 | 162.652 | 67.012 | 39.320 | 50.678 | 39.320 | 50.678 | 39.320 | 50.678 | 39.320 |
| m4_hourly | 12 | 2 | 7.560 | 6.199 | 5.024 | 11.241 | 12.736 | 9.189 | 10.970 | 6.199 | 5.024 | 6.199 | 5.024 | 6.199 | 5.024 | 6.199 |
| saugeenday | 1 | 3 | 67.965 | 45.168 | 43.791 | 56.389 | 56.717 | 46.812 | 56.313 | 45.168 | 43.791 | 45.168 | 43.791 | 45.168 | 43.791 | 45.168 |
| solar | 12 | 3 | 28.985 | 72.461 | 51.801 | 147.706 | 151.637 | 144.227 | 147.540 | 72.461 | 51.801 | 72.461 | 51.801 | 72.461 | 51.801 | 72.461 |
| us_births | 1 | 3 | 4.777 | 2.801 | 2.118 | 3.174 | 5.148 | 4.505 | 3.836 | 2.801 | 2.118 | 2.801 | 2.118 | 2.801 | 2.118 | 2.801 |

## CRPS per variante

| dominio | serie | origini/serie | T28 | T123 | T28-cal | T123-cal | Ens+28 | Ens+123 | Resid+28 | Resid+123 | ACI+28 | ACI+123 | Auto |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M5 | 33 | 52 | 359.0288 | 343.4832 | 368.4249 | 353.6897 | 367.0684 | 347.8667 | 367.0684 | 347.8667 | 376.7747 | 358.9572 | 359.0288 |
| energia | 2 | 85 | 0.1850 | 0.1855 | 0.1850 | 0.1855 | 0.1981 | 0.1989 | 0.1981 | 0.1989 | 0.1981 | 0.1989 | 0.1850 |
| Wikipedia | 1 | 52 | 2946031.7712 | 2842051.5965 | 2966695.3593 | 2892534.9211 | 3107369.6403 | 2933601.6404 | 3107369.6403 | 2933601.6404 | 3145273.7822 | 2991962.4397 | 2946031.7712 |
| M4 Daily | 200 | 12 | 72.2615 | 71.6317 | 72.2615 | 71.6317 | 72.3128 | 72.2328 | 72.3128 | 72.2328 | 72.3128 | 72.2328 | 72.2615 |
| car_parts_with_missing | 12 | 3 | 0.3995 | 0.3958 | 0.3995 | 0.3958 | 0.3995 | 0.3958 | 0.3995 | 0.3958 | 0.3995 | 0.3958 | 0.3995 |
| hospital | 12 | 3 | 9.4816 | 9.5056 | 9.4816 | 9.5056 | 9.4816 | 9.5056 | 9.4816 | 9.5056 | 9.4816 | 9.5056 | 9.4816 |
| jena_weather | 12 | 3 | 11.0576 | 10.7049 | 11.0576 | 10.7049 | 11.0576 | 10.7049 | 11.0576 | 10.7049 | 11.0576 | 10.7049 | 11.0576 |
| m4_hourly | 12 | 2 | 9.4336 | 9.0868 | 9.4336 | 9.0868 | 9.4336 | 9.0868 | 9.4336 | 9.0868 | 9.4336 | 9.0868 | 9.4336 |
| saugeenday | 1 | 3 | 16.0153 | 15.9482 | 16.0153 | 15.9482 | 16.0153 | 15.9482 | 16.0153 | 15.9482 | 16.0153 | 15.9482 | 16.0153 |
| solar | 12 | 3 | 9.0411 | 8.9023 | 9.0411 | 8.9023 | 9.0411 | 8.9023 | 9.0411 | 8.9023 | 9.0411 | 8.9023 | 9.0411 |
| us_births | 1 | 3 | 215.6758 | 152.3286 | 215.6758 | 152.3286 | 215.6758 | 152.3286 | 215.6758 | 152.3286 | 215.6758 | 152.3286 | 215.6758 |

## Pipeline calibrata — copertura, pinball, WQL, CRPS

| Dominio | H | Serie | Origini/serie | Variante | Cov. 50% | Cov. 80% | Cov. 90% | PB .1 | PB .5 | PB .9 | WQL | CRPS |
| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M5 | 28 | 33 | 52 | 28M | 0.5285 | 0.8335 | 0.9188 | 134.8369 | 250.8063 | 126.5202 | 0.0655 | 376.7747 |
| M5 | 28 | 33 | 52 | 123M | 0.5363 | 0.8392 | 0.9275 | 127.1688 | 237.1485 | 123.4163 | 0.0627 | 358.9572 |
| energia | 24 | 2 | 85 | 28M | 0.4733 | 0.7360 | 0.8248 | 0.0541 | 0.1365 | 0.0765 | 0.2660 | 0.1981 |
| energia | 24 | 2 | 85 | 123M | 0.4652 | 0.7287 | 0.8206 | 0.0551 | 0.1363 | 0.0770 | 0.2660 | 0.1989 |
| Wikipedia | 7 | 1 | 52 | 28M | 0.4973 | 0.7967 | 0.8929 | 865415.3640 | 2168833.3687 | 1196029.3860 | 0.0126 | 3145273.7822 |
| Wikipedia | 7 | 1 | 52 | 123M | 0.5000 | 0.7995 | 0.8984 | 870004.1092 | 2036546.3549 | 1142780.3351 | 0.0120 | 2991962.4397 |
| M4 Daily | 14 | 200 | 12 | 28M | 0.4897 | 0.7848 | 0.8847 | 26.1130 | 48.3993 | 24.0492 | 0.0176 | 72.3128 |
| M4 Daily | 14 | 200 | 12 | 123M | 0.4863 | 0.7776 | 0.8782 | 26.1622 | 48.3776 | 23.9792 | 0.0176 | 72.2328 |
| car_parts_with_missing | 6 | 12 | 3 | 28M | 0.6806 | 0.8657 | 0.9815 | 0.0387 | 0.2653 | 0.2354 | 1.1881 | 0.3995 |
| car_parts_with_missing | 6 | 12 | 3 | 123M | 0.6389 | 0.9120 | 0.9722 | 0.0387 | 0.2711 | 0.2243 | 1.1423 | 0.3958 |
| hospital | 12 | 12 | 3 | 28M | 0.6644 | 0.9190 | 0.9722 | 3.3567 | 6.0505 | 3.9382 | 0.1129 | 9.4816 |
| hospital | 12 | 12 | 3 | 123M | 0.6296 | 0.9074 | 0.9699 | 2.9402 | 6.3607 | 3.8761 | 0.1096 | 9.5056 |
| jena_weather | 144 | 12 | 3 | 28M | 0.6358 | 0.8845 | 0.9564 | 2.6395 | 8.4436 | 2.8646 | 0.2720 | 11.0576 |
| jena_weather | 144 | 12 | 3 | 123M | 0.6543 | 0.8630 | 0.9356 | 2.2600 | 8.3917 | 2.7812 | 0.2829 | 10.7049 |
| m4_hourly | 24 | 12 | 2 | 28M | 0.4705 | 0.8125 | 0.9201 | 2.9332 | 6.6539 | 3.3313 | 0.0379 | 9.4336 |
| m4_hourly | 24 | 12 | 2 | 123M | 0.4878 | 0.7830 | 0.8906 | 2.8505 | 6.1006 | 3.4550 | 0.0346 | 9.0868 |
| saugeenday | 7 | 1 | 3 | 28M | 0.2381 | 0.7143 | 0.8571 | 2.4810 | 11.0594 | 8.2914 | 0.2497 | 16.0153 |
| saugeenday | 7 | 1 | 3 | 123M | 0.3333 | 0.7143 | 0.8095 | 2.4446 | 10.8321 | 8.7504 | 0.2489 | 15.9482 |
| solar | 24 | 12 | 3 | 28M | 0.7789 | 0.8819 | 0.9375 | 2.7784 | 6.5819 | 2.0208 | 0.8379 | 9.0411 |
| solar | 24 | 12 | 3 | 123M | 0.7789 | 0.8819 | 0.9306 | 2.8726 | 6.5031 | 1.9589 | 0.8529 | 8.9023 |
| us_births | 7 | 1 | 3 | 28M | 0.6667 | 0.9048 | 0.9524 | 94.8313 | 139.4716 | 59.3384 | 0.0206 | 215.6758 |
| us_births | 7 | 1 | 3 | 123M | 0.4762 | 0.9048 | 0.9524 | 58.3888 | 105.3472 | 42.0596 | 0.0145 | 152.3286 |

## Scelta automatica e criteri

| Dominio/H | Selezionato | Pipeline completa | MAE scalato T28 | MAE scalato candidato | CRPS T28 sviluppo | CRPS candidato sviluppo |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| car_parts_with_missing:6 | timestral_28m | no | 0.9830 | 0.9830 | — | — |
| energy:24 | timestral_28m | no | 0.9327 | 0.9428 | — | — |
| hospital:12 | timestral_28m | no | 0.5152 | 0.5152 | — | — |
| jena_weather:144 | timestral_28m | no | 4.9485 | 4.9485 | — | — |
| m4_hourly:24 | timestral_28m | no | 1.3394 | 1.3394 | — | — |
| macro:14 | timestral_28m | no | 1.1985 | 1.1619 | — | — |
| retail:28 | timestral_28m | no | 0.8668 | 0.8811 | 0.7541 | 0.7683 |
| saugeenday:7 | timestral_28m | no | 1.1013 | 1.1013 | — | — |
| solar:24 | timestral_28m | no | 0.8792 | 0.8792 | — | — |
| us_births:7 | timestral_28m | no | 0.7156 | 0.7156 | — | — |
| web_traffic:7 | timestral_28m | no | 0.7401 | 0.7865 | 0.5538 | 0.5849 |

| Criterio | Esito numerico |
| --- | --- |
| pipeline_auto MASE ratio ≤ 1.01 | 11/11; max 1.0000 |
| pipeline_auto CRPS ratio ≤ 1.05 | 11/11; max 1.0000 |
| Varianti calibrate CRPS ratio ≤ 1.05 | 18/22; max 1.0719 |
| Copertura entro ±3 pp, tutti i livelli | 6/22 gruppi |
| CRPS calibrato ≤ membro | 14/22 gruppi |
| Skill M5 vs SN, limite inferiore bootstrap 95% > 0 | 0.2706 |
| DM/Holm significativo per pipeline vs T28 | 0/11 domini |
| Stabilità due repliche | 1/1; holdout 0/0 |

## Gate correzione residui — sviluppo

| Dominio/H | Variante | Origini valutate | Minimo | Applica | Motivo |
| --- | --- | ---: | ---: | --- | --- |
| car_parts_with_missing/6 | 123M | 1 | 5 | no | insufficient_mature_development_origins |
| energy/24 | 123M | 5 | 5 | no | rolling_development_mae_not_improved |
| hospital/12 | 123M | 1 | 5 | no | insufficient_mature_development_origins |
| jena_weather/144 | 123M | 1 | 5 | no | insufficient_mature_development_origins |
| m4_hourly/24 | 123M | 1 | 5 | no | insufficient_mature_development_origins |
| macro/14 | 123M | 4 | 5 | no | insufficient_mature_development_origins |
| retail/28 | 123M | 5 | 5 | no | rolling_development_mae_not_improved |
| saugeenday/7 | 123M | 1 | 5 | no | insufficient_mature_development_origins |
| solar/24 | 123M | 1 | 5 | no | insufficient_mature_development_origins |
| us_births/7 | 123M | 1 | 5 | no | insufficient_mature_development_origins |
| web_traffic/7 | 123M | 5 | 5 | no | rolling_development_mae_not_improved |
| car_parts_with_missing/6 | 28M | 1 | 5 | no | insufficient_mature_development_origins |
| energy/24 | 28M | 5 | 5 | no | rolling_development_mae_not_improved |
| hospital/12 | 28M | 1 | 5 | no | insufficient_mature_development_origins |
| jena_weather/144 | 28M | 1 | 5 | no | insufficient_mature_development_origins |
| m4_hourly/24 | 28M | 1 | 5 | no | insufficient_mature_development_origins |
| macro/14 | 28M | 4 | 5 | no | insufficient_mature_development_origins |
| retail/28 | 28M | 5 | 5 | no | rolling_development_mae_not_improved |
| saugeenday/7 | 28M | 1 | 5 | no | insufficient_mature_development_origins |
| solar/24 | 28M | 1 | 5 | no | insufficient_mature_development_origins |
| us_births/7 | 28M | 1 | 5 | no | insufficient_mature_development_origins |
| web_traffic/7 | 28M | 5 | 5 | no | rolling_development_mae_not_improved |

## M5 — MAE per serie prima/dopo correzione

| Serie | Origini | Rapporto 28M | Rapporto 123M |
| --- | ---: | ---: | ---: |
| m5:category:FOODS | 52 | 1.0000 | 1.0000 |
| m5:category:HOBBIES | 52 | 1.0000 | 1.0000 |
| m5:category:HOUSEHOLD | 52 | 1.0000 | 1.0000 |
| m5:department:FOODS_1 | 52 | 1.0000 | 1.0000 |
| m5:department:FOODS_2 | 52 | 1.0000 | 1.0000 |
| m5:department:FOODS_3 | 52 | 1.0000 | 1.0000 |
| m5:department:HOBBIES_1 | 52 | 1.0000 | 1.0000 |
| m5:department:HOBBIES_2 | 52 | 1.0000 | 1.0000 |
| m5:department:HOUSEHOLD_1 | 52 | 1.0000 | 1.0000 |
| m5:department:HOUSEHOLD_2 | 52 | 1.0000 | 1.0000 |
| m5:state:CA | 52 | 1.0000 | 1.0000 |
| m5:state:TX | 52 | 1.0000 | 1.0000 |
| m5:state:WI | 52 | 1.0000 | 1.0000 |
| m5:state_category:CA:FOODS | 52 | 1.0000 | 1.0000 |
| m5:state_category:CA:HOBBIES | 52 | 1.0000 | 1.0000 |
| m5:state_category:CA:HOUSEHOLD | 52 | 1.0000 | 1.0000 |
| m5:state_category:TX:FOODS | 52 | 1.0000 | 1.0000 |
| m5:state_category:TX:HOBBIES | 52 | 1.0000 | 1.0000 |
| m5:state_category:TX:HOUSEHOLD | 52 | 1.0000 | 1.0000 |
| m5:state_category:WI:FOODS | 52 | 1.0000 | 1.0000 |
| m5:state_category:WI:HOBBIES | 52 | 1.0000 | 1.0000 |
| m5:state_category:WI:HOUSEHOLD | 52 | 1.0000 | 1.0000 |
| m5:store:CA_1 | 52 | 1.0000 | 1.0000 |
| m5:store:CA_2 | 52 | 1.0000 | 1.0000 |
| m5:store:CA_3 | 52 | 1.0000 | 1.0000 |
| m5:store:CA_4 | 52 | 1.0000 | 1.0000 |
| m5:store:TX_1 | 52 | 1.0000 | 1.0000 |
| m5:store:TX_2 | 52 | 1.0000 | 1.0000 |
| m5:store:TX_3 | 52 | 1.0000 | 1.0000 |
| m5:store:WI_1 | 52 | 1.0000 | 1.0000 |
| m5:store:WI_2 | 52 | 1.0000 | 1.0000 |
| m5:store:WI_3 | 52 | 1.0000 | 1.0000 |
| m5:total | 52 | 1.0000 | 1.0000 |

28M: <1 0/33, =1 33/33, >1 0/33; mediana 1.0000; min/max 1.0000/1.0000.  
123M: <1 0/33, =1 33/33, >1 0/33; mediana 1.0000; min/max 1.0000/1.0000.

## Fase 4 — selezione automatica tra cinque candidati

`pipeline_auto` sceglie tra cinque candidati: `timestral_28m`, `timestral_123m`, l'ensemble 28M/123M (`ensemble_timestral_pair`) e la pipeline con correzione dei residui e calibrazione su 28M e su 123M. La scelta usa solo le origini di sviluppo (exploration). Il 123M entra solo con il gate di approvazione dei pesi.

Il benchmark riusa le previsioni Timestral e seasonal-naive dal checkpoint precedente quando l'identità (SHA dei sorgenti e revisioni dei provider) coincide, e ricalcola solo ciò che è cambiato. Due repliche indipendenti del post-processing devono produrre lo stesso hash di proiezione. La partizione `final` non viene mai prevista né valutata.

Domini principali: retail, energy, macro, web_traffic. I sette domini GIFT sono esplorativi.

Criteri di valutazione: MASE di `pipeline_auto` non peggiore del miglior Timestral singolo di oltre l'1%, CRPS non peggiore di oltre il 5%, holdout 0/0 e repliche stabili. I risultati numerici restano negli artefatti locali (`.local/phase1c/phase4-r1/report.json`).

## Fase 5 — regola di scelta con significatività e covariate

### Regola di scelta (prodotto e benchmark)

Implementata in `src/forecast_anything/providers/pipeline_selection.py`, condivisa da `pipeline_auto` e dal benchmark (`benchmarks/phase5_auto.py`). Il bootstrap è in `src/forecast_anything/evaluation/paired_bootstrap.py`, lo stesso per prodotto e benchmark.

- Livello 1: `timestral_28m`, `timestral_123m`. Vince il MAE scalato di sviluppo più basso, senza test.
- Livello 2: ensemble 28M/123M e varianti con covariate (calendario nel prodotto; `cov_v2` nel benchmark).
- Livello 3: pipeline con 28M e pipeline con 123M.
- Un candidato di livello superiore sostituisce quello scelto finora solo se il limite inferiore al 95% del bootstrap a blocchi accoppiato del miglioramento relativo MASE è > 0. Il bootstrap usa le origini exploration, seme fisso 20261119 e blocchi di lunghezza ceil(orizzonte/stride).
- Se entrambi i candidati hanno quantili, il CRPS di sviluppo grezzo dello sfidante non deve superare quello dell'incumbente di oltre lo 0,5%. Si confronta il CRPS grezzo perché la calibrazione è tarata solo per alcuni candidati: confrontare un CRPS calibrato con uno grezzo favorirebbe i candidati calibrati. La calibrazione si applica al candidato scelto solo se migliora il suo CRPS di sviluppo.
- Con meno di 8 origini di sviluppo nessuna sostituzione oltre il livello 1.

La regola è stata fissata il 2026-11-19, dopo la validazione della Fase 4; l'holdout resta intatto.

Test: `tests/unit/test_pipeline_selection.py` (rumore, miglioramento stabile, meno di 8 origini, 28M contro 123M, tolleranza CRPS) e `tests/unit/test_phase5_benchmark.py` (anti-leakage sulle origini selection, copertura delle covariate, criterio di accettazione).

### Covariate di calendario

- Prodotto: `evaluation/calendar_covariates.py` genera canali di calendario deterministici: giorno della settimana e stagionalità annuale in sin/cos, ora del giorno per frequenze orarie, festività da `holiday_calendar` ("none" | "US" | "FR"). `evaluation/holidays.py` contiene le festività US e FR; la Pasqua è calcolata con l'algoritmo di Meeus/Jones/Butcher. L'opzione `calendar_covariates` vale "off" di default; con "auto" il candidato con covariate di calendario entra nella scelta a livello 2 e passa solo se supera la regola. Il wrapper è `providers/calendar_member.py`.
- Benchmark: `benchmarks/phase5_covariates.py` costruisce tre livelli per dominio. `nocov` non usa covariate. `cov_v1` usa le covariate esistenti (SNAP e prezzi delle settimane completate su M5). `cov_v2` aggiunge il calendario: eventi M5 su retail, ora del giorno, giorno della settimana, stagionalità e festività FR su energia, giorno della settimana, stagionalità e fine anno su Wikipedia. Ogni osservazione ha `available_at` uguale all'origine; le covariate coprono storia più orizzonte.

### Identità ed equivalenza dichiarata

Il checkpoint della Fase 5 riusa le previsioni della Fase 4 solo se l'identità coincide. `benchmarks/phase5_equivalence.py` accetta una sola differenza dichiarata: `classical_statsforecast.py` tra i commit 8fb8a61 e 6882281, dove cambia solo un'annotazione di tipo per mypy. L'equivalenza vale solo per quella coppia esatta di hash e solo dopo un replay su HEAD che riproduce bit per bit punti e quantili di ETS, Theta e AutoARIMA su un campione deterministico di job, inclusi job con periodo stagionale lungo. Ogni altra differenza di hash blocca il riuso. Equivalenza e replay sono registrati nell'identità del checkpoint.

### Valutazione

Per ogni dominio principale e per 28M e 123M si confrontano `nocov`, `cov_v1` e `cov_v2` con MASE, sMAPE, CRPS e copertura 50/80/90. I confronti usano il bootstrap a blocchi accoppiato al 95% e Diebold-Mariano con correzione di Holm. Due repliche del post-processing devono avere lo stesso hash di proiezione. I risultati numerici restano negli artefatti locali (`.local/phase1c/phase5-r1/report.json`).

## Riproduzione

Comandi e dipendenze: [README benchmark](README.md#phase-1c--seasonal-multi-series-pipeline).
Run: `benchmarks.pipeline_ablation`; artefatti e dati in `.local/phase1c/`.
