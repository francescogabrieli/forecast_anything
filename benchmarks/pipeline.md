# Phase 1c — pipeline seasonal multi-serie

Questo documento descrive il metodo del benchmark `phase1c` e come riprodurlo. I risultati numerici restano negli artefatti locali in `.local/phase1c/` (`report.json` di ogni run).

Manifest SHA-256: `716c4754f8133dba7156d15e884cfbacdc76767077013b9b8d461617a8bbb5ef`  
Partizioni valutate: exploration, selection. La partizione `final` è riservata e non viene mai prevista né valutata.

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

## Varianti e metriche

Il benchmark confronta seasonal naive, Timestral 28M e 123M, ETS, Theta e AutoARIMA stagionali, gli ensemble, l'output con correzione dei residui e la pipeline calibrata. Metriche: MASE, sMAPE, CRPS, pinball, WQL e copertura dei livelli 50/80/90. I confronti usano il bootstrap a blocchi accoppiato al 95% e Diebold-Mariano con correzione di Holm. Due repliche devono produrre lo stesso hash di proiezione.

La correzione dei residui (ridge, scalata per serie) si applica solo se supera un gate di sicurezza sullo sviluppo: almeno 5 origini mature e miglioramento in almeno il 60% di esse. La calibrazione (ACI/CQR per serie) si applica al candidato scelto solo se migliora il suo CRPS di sviluppo.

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
