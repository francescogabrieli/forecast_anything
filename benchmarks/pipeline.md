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

## Fase 6 — stabilità della scelta e affidabilità

La Fase 6 cambia solo la regola di scelta tra i candidati. Non introduce modelli né riaddestra quelli esistenti: riusa le previsioni del checkpoint della Fase 5 e riesegue il post-processing. Principio: un candidato di livello superiore deve vincere in modo coerente nel tempo, non solo in media. La regola è la stessa per tutti i domini e per il prodotto.

### Regola di stabilità

Implementata in `src/forecast_anything/providers/pipeline_selection.py`, condivisa da `pipeline_auto` e dal benchmark.

- Blocchi: le origini exploration, unione dei candidati e in ordine cronologico, sono divise in K = 3 blocchi consecutivi. Le dimensioni differiscono di al più un'origine; i blocchi più vecchi ricevono l'origine in più.
- Applicabilità: la sostituzione oltre il livello 1 richiede almeno 8 origini in totale e almeno 4 origini per blocco. Sotto queste soglie resta il livello 1, come nella Fase 5.
- Sostituzione: uno sfidante di livello superiore sostituisce il candidato scelto solo se valgono tutte queste condizioni:
  - (a) il limite inferiore al 95% del bootstrap a blocchi accoppiato, sulle origini exploration, del miglioramento relativo MASE è > 0 (regola della Fase 5);
  - (b) il miglioramento relativo medio del MASE è > 0 in ciascuno dei tre blocchi;
  - (c) il limite inferiore al 95% dello stesso bootstrap, calcolato sul solo blocco più recente, è ≥ −0,5%. È la stessa tolleranza di materialità già usata per il CRPS;
  - (d) la guardia sul CRPS grezzo della Fase 5 resta invariata.
- In caso di dubbio resta il candidato più semplice. Il bootstrap resta quello condiviso, con seme fisso e blocchi di lunghezza ceil(orizzonte/stride).
- Il registro della decisione riporta, per ogni sfidante, il miglioramento medio di ciascun blocco, il limite inferiore sul blocco recente e il motivo dell'esito.

### Indicatore di affidabilità

L'indicatore usa solo le origini exploration e ha tre livelli.

- `low`: meno di 8 origini di sviluppo, nessun candidato alternativo da confrontare, oppure il candidato scelto non ha la perdita media più bassa in nessun blocco.
- `high`: almeno 12 origini di sviluppo; il candidato scelto ha la perdita media più bassa in tutti e tre i blocchi, confrontando solo le coppie serie-origine comuni a tutti i candidati; il limite inferiore al 95% del bootstrap del suo miglioramento relativo rispetto al secondo classificato, cioè il miglior MAE di sviluppo tra gli altri candidati, è > 0.
- `medium`: negli altri casi.

Il livello è registrato nel record della decisione, nelle assumptions della previsione e nella presentazione del risultato. Non dipende da valori reali delle origini selection né dalla validazione.

### Verifica e riproduzione

- Test sintetici: un candidato che vince in media ma perde nel blocco recente non viene scelto; uno che vince in tutti i blocchi viene scelto; con meno di 4 origini per blocco resta il livello 1; cambiare i valori delle origini selection non cambia scelta né indicatore; l'indicatore ha i tre valori nei casi previsti.
- Criterio di valutazione: MASE della scelta automatica non oltre 1,01 e CRPS non oltre 1,05 rispetto al miglior Timestral singolo, su retail, energy, macro e web_traffic. I domini GIFT sono esplorativi. Holdout 0/0 e due repliche con lo stesso hash di proiezione.
- Riproduzione del post-processing dal checkpoint della Fase 5, senza modelli: `python -m benchmarks.pipeline_ablation --replicate 1 --manifest benchmarks/phase1c-manifest.yaml --prepared .local/phase1c/data --split-file benchmarks/splits/phase1c.json --reuse-artifacts .local/phase1c/phase5-r1/forecast_artifacts.jsonl --output .local/phase1c/phase6-r1`.
- La regola è stata fissata il 2026-11-20 alle 21:56 (CET), dopo la validazione della Fase 5 e prima del post-processing della Fase 6. Il test definitivo resta l'holdout della Fase 11.

## Fase 7 — incertezza composta con traiettorie congiunte

Scopo: rispondere a domande composte (totali su un orizzonte, somme tra serie, eventi su una finestra) a partire dai quantili marginali di `timestral_123m`, senza caricare il modello. Il modello da solo dà quantili per singolo punto e non dice come combinarli: le traiettorie congiunte sono la forma che rende possibile la combinazione.

### Generatore di traiettorie congiunte

- Marginali: per ogni cella (serie, istante) la funzione quantile è l'interpolazione lineare sui 21 livelli 0,01…0,99 del modello, resa monotona con il massimo cumulativo.
- Code: il livello di campionamento è limitato a [0,01; 0,99]. Non c'è estrapolazione: i valori fuori da questo intervallo sono bloccati al quantile 0,01 o 0,99. Motivo: un'estrapolazione inventerebbe code non osservate; il blocco le rende conservative e uguali per tutti i metodi a confronto.
- Campioni: N = 1000 nel benchmark. Nel prodotto il default è 1000 e il massimo 10000.
- Seme: costante di benchmark, derivata per unità di valutazione in modo deterministico. Nel prodotto il seme è un'opzione dichiarata.
- Candidati (esattamente tre):
  - C1, Schaake con pannelli di errore di Timestral (osservato − mediana) delle origini precedenti già mature, cioè con tutti i valori reali disponibili (`available_at`) entro l'origine corrente.
  - C2, copula gaussiana con correlazione di rango stimata da pannelli di errore di seasonal naive dalla storia completa. Il lag per l'orizzonte h è periodo × ⌈h/periodo⌉, riferito all'origine. Correlazione di rango, con restringimento R_s = 0,5·R + 0,5·I e riparazione a matrice definita positiva (autovalori ≥ 10⁻⁶, diagonale 1).
  - C3, Schaake con gli stessi pannelli di C2.
- Schaake: per cella d, il rango r_{k,d} del pannello k tra i K pannelli (1…K). Il campione i usa il pannello k(i) = i mod K e u_{i,d} = (r_{k(i),d} − 1 + U_{i,d}) / K, con U uniforme indipendente e seme fisso. Il valore è x_{i,d} = Q_d(u_{i,d}).
- Supporto minimo: almeno 20 pannelli mature per gruppo di celle. Sotto il minimo l'errore è `insufficient_joint_support`. Nessuna ricaduta silenziosa sull'indipendenza.
- Identità: `sample_group_id` lega metodo, previsione base, digest del supporto, `as_of`, seme e numero di campioni. Le assumptions registrano metodo, numero di pannelli e il fatto che i marginali vengono da Timestral.

### Quantità e candidato per dominio (benchmark)

- Quantità primaria, con unità = gruppo × origine:
  - retail: totale a 28 giorni dei 10 negozi (somma tra serie e nel tempo);
  - energy: totale a 24 ore per serie;
  - macro: totale a 14 giorni per serie;
  - web_traffic: totale a 7 giorni.
- Evento secondario, `any_exceed`: il massimo sulla finestra supera la soglia (confronto strict). La soglia è il 75° percentile dei massimi di finestra delle unità exploration, con interpolazione lineare. Su retail l'evento è sul totale giornaliero dei 10 negozi.
- CRPS confrontato: CRPS campionario divisa per la scala di storia della serie (`history_scale`; per retail la somma delle scale dei 10 negozi). La CRPS grezza è riportata a titolo informativo.
- Candidato JOINT per dominio: tra C1, C2 e C3, quello con CRPS scalato medio più basso sulle origini exploration comuni. A parità vince il più semplice, nell'ordine C2, C3, C1. Un candidato è eleggibile se ha supporto in almeno metà delle unità exploration. Le origini comuni sono le unità in cui tutti i candidati eleggibili hanno supporto; servono almeno 8 unità comuni.
- Baseline, tutte con gli stessi marginali di `timestral_123m`:
  - B1, somma dei quantili: campioni comonotoni, x_i,d = Q_d((i + 0,5)/N) sommati;
  - B2, indipendenza: campioni indipendenti per cella con stesso N e stesso seme;
  - B3, somma delle mediane: punto deterministico, CRPS = errore assoluto, evento con probabilità 0 o 1.

### Validazione e metriche

- Insieme valutato: unità selection in cui il JOINT scelto ha supporto. Tutti i metodi sono valutati su questo stesso insieme, e il numero di unità è riportato.
- Metriche: CRPS campionario della quantità primaria; copertura empirica degli intervalli centrali al 50, 80 e 90%, con intervallo binomiale di Wilson al 95% e numerosità; Brier dell'evento (probabilità campionaria); Brier della frequenza storica come riferimento descrittivo.
- Confronti: bootstrap a blocchi accoppiato per unità sul miglioramento relativo del CRPS scalato di JOINT rispetto a B1, B2 e B3, con seme fisso e blocchi di lunghezza ceil(orizzonte/stride). Diebold-Mariano con correzione di Newey-West sulle perdite medie per origine, e correzione di Holm sui tre confronti per dominio.

### Criterio V2

Un dominio passa se, sulla quantità primaria:
- (a) il CRPS scalato di JOINT è migliore di B1, B2 e B3, con limite inferiore al 95% del bootstrap relativo > 0 per ciascuno;
- (b) la copertura dell'intervallo all'80% di JOINT è tra 77% e 83%.

V2 è raggiunto se passano almeno tre domini principali su quattro. Il Brier è secondario e non conta per V2. I domini GIFT non partecipano.

### Prodotto: opzione `joint_paths` del nodo di previsione

- Un nodo `forecast` chiede traiettorie congiunte con `options.joint_paths = {method, samples, seed, seasonal_period}`. Senza questa opzione il nodo espone solo `point` e `marginal_quantiles`, come prima.
- `method`: `seasonal_naive_gaussian_copula` (C2) oppure `seasonal_naive_schaake` (C3). C1 non è offerto nel prodotto, perché richiede previsioni passate. `samples` va da 1 a 10000, con default 1000. `seed` e `seasonal_period` sono obbligatori.
- Il provider di base fornisce i quantili marginali. Il runtime li converte in traiettorie congiunte, con la stessa logica di pannelli del benchmark, sulla storia dello snapshot disponibile all'origine (ultimo istante osservato).
- Il risultato ha un `sample_group_id` che lega metodo, previsione base, supporto, origine, seme e numero di campioni. Operatori `any_exceed` e `sum_aligned` accettano queste traiettorie senza modifiche, a condizione che gli input condividano il gruppo.
- La presentazione del risultato dichiara metodo e numero di campioni solo quando il risultato è congiunto.

### Limiti dichiarati

- Pannelli C2 e C3 dalla storia completa (modifica del 2026-11-21 alle 10:10:21 CET, dopo il conteggio dei pannelli e prima di ogni run di validazione; vedi sezione «Modifica del pre-registro»). La finestra di `series_context` negli artefatti è troppo corta per il supporto richiesto.
- Nel prodotto C1 non è disponibile, perché non ci sono previsioni passate nella richiesta. Il prodotto usa C2 o C3 con pannelli dalla storia dello snapshot.
- La somma tra nodi distinti richiede un gruppo congiunto comune. Il grafo oggi la rifiuta con `incompatible_samples`: la dipendenza tra serie vive nello stesso nodo.

### Modifica del pre-registro (2026-11-21 alle 10:10:21 CET)

Motivo: lo `series_context` degli artefatti contiene solo 28 osservazioni per serie e origine. Contando i pannelli, il supporto di C2 e C3 è risultato insufficiente sui domini con poche origini exploration. La modifica è stata fissata prima di qualsiasi run di validazione. Non ho letto metriche di validazione per fissarla.

- Fonte dei pannelli C2 e C3: la storia completa dei dati preparati (`.local/phase1c/data/<dataset>.csv`), con solo osservazioni con `available_at` ≤ origine corrente. Un pannello usa solo valori già disponibili all'origine e alla sua scadenza.
- Passo tra i pannelli storici: un'unità di frequenza (un giorno, o un'ora per energia). I pannelli si sovrappongono, perché l'orizzonte è più lungo del passo.
- Cella completa: un pannello è utilizzabile solo se tutti i suoi valori sono osservati. Nessuna imputazione.
- Finestra massima: i 365 pannelli utilizzabili più recenti, stesso tetto per tutti i domini. Motivo: la storia lontana è meno rappresentativa (non stazionaria) e il costo di calcolo cresce con la storia. Non è scelto in base ai risultati.
- Invariati: MIN_PANELS = 20, la regola di eleggibilità (supporto in almeno metà delle unità exploration) e ogni altra regola. C1 (pannelli Timestral) resta costruito sugli artefatti: dove non ha supporto in exploration non è eleggibile, e viene riportato.
- Prodotto: la stessa logica, con i pannelli dalla storia dello snapshot disponibile all'as_of.
- Dichiarazione: durante il test di fumo, prima di questa modifica, ho stampato metriche su 30 unità selection di un dominio (web_traffic) su un sottoinsieme. Non ho usato quelle metriche per la modifica: il motivo è il conteggio dei pannelli.

### Verifica e riproduzione

- Test sintetici: marginali riprodotti entro l'errore Monte Carlo; con dipendenza positiva nota JOINT migliora B2; con dipendenza nulla JOINT ≈ B2; anti-leakage su valori non ancora maturi; supporto insufficiente con errore esplicito; determinismo rispetto a seme, ordine degli input e prefisso dei campioni per C2 e B2.
- Riproduzione del post-processing dagli artefatti della Fase 5, senza modelli: `python -m benchmarks.phase7_joint --artifacts .local/phase1c/phase5-r1/forecast_artifacts.jsonl --data-dir .local/phase1c/data --output .local/phase1c/phase7-r1`.
- Il metodo è stato fissato il 2026-11-21 alle 09:58:18 CET; la modifica dei pannelli è del 2026-11-21 alle 10:10:21 CET; entrambe sono prima del run di validazione. Il test definitivo resta l'holdout della Fase 11.

## Fase 7b — pannelli di errore di Timestral per il candidato C1 (analisi adattiva)

Questa fase è decisa DOPO aver visto la validazione della Fase 7. È un'analisi adattiva, dichiarata come tale. La prova definitiva resta l'holdout della Fase 11.

Motivazione: nella Fase 7, C1 non era eleggibile su retail, energy e macro, perché gli artefatti non contenevano abbastanza origini passate. C2 e C3 stimano la dipendenza dagli errori del seasonal naive. Ipotesi: la dipendenza degli errori di Timestral è diversa da quella del seasonal naive. Questa fase cambia solo la fonte dei pannelli di C1. Tutto il resto del protocollo della Fase 7 resta identico.

- Origini storiche: per ciascun dataset dei quattro domini principali (`m5_hierarchy`, `m4_daily`, `energy_active`, `energy_reactive`, `wikipedia`) e per ciascun gruppo di calendario, un'origine ogni `selection_stride` del manifest (7, 7, 24, 24, 14 passi). La prima origine ha almeno `min_history` osservazioni nella storia completa senza valori mancanti. L'ultima origine ha l'ultimo target ≤ `selection_end` della serie, preso come minimo nel gruppo. Nessun target cade nella partizione final.
- Batch: le serie di un gruppo di calendario valide all'origine secondo la regola della Fase 1c (storia completa senza valori mancanti, almeno `min_history` osservazioni, target non mancanti). Il batch è quindi quello della Fase 1c quando le serie coincidono, e viene verificato.
- Previsioni: `timestral_123m`, con la stessa configurazione della Fase 7. È il provider di `_providers()` della Fase 1c (checkpoint `5a147287…`, CPU fp32, 4 thread, 21 livelli). La richiesta è costruita con `request_for` e `_member_request`, con opzioni vuote. Per il retail (`m5_hierarchy`) il membro `timestral_123m` della Fase 5 è la variante cov_v1, che riceve covariate note in anticipo (calendario, SNAP e prezzi) da `M5FeatureContext`: le richieste 7b di quel dominio le replicano con lo stesso contesto. Identità verificata prima del run: la revisione del provider deve coincidere con `provider_revision` degli artefatti di Fase 5.
- Correzione del pre-registro, fissata il 2026-11-21 alle 10:47:17 CET, prima del nuovo run. Il testo precedente diceva «nessuna covariata» per tutti i domini, ma il retail usa covariate note in anticipo nel membro della Fase 5. Il controllo di coincidenza su un campione (Fase 7b, prima di qualsiasi metrica) ha trovato differenze su retail e coincidenza esatta su m4; energia e web non erano ancora nel campione al momento del controllo e saranno verificati sul checkpoint completo. Il run abortito con la configurazione errata è conservato in `checkpoint-aborted-no-m5-covariates.jsonl` e non è usato.
- Pannello C1 di un'origine storica `s` per la serie `x`: errore `e_s,h = osservato − mediana (quantile 0,5)` per h = 1…H. Usato solo se tutte le celle sono osservate. Nessuna imputazione. Per retail il gruppo è quello della Fase 7 (i 10 negozi, 28 giorni).
- Eleggibilità per l'origine valutata `t`: un pannello `s` è eleggibile solo se `s < t` e tutti i suoi target hanno `available_at ≤ t`. Si usano i 365 pannelli eleggibili più recenti, come per C2 e C3.
- Coincidenza con gli artefatti di Fase 5: per le origini comuni (stesso gruppo e stessa origine), il quantile 0,5 deve coincidere con tolleranza relativa 10⁻⁶. Se non coincide, il run si ferma e le differenze vanno riportate.
- Invariati: MIN_PANELS = 20, regola di eleggibilità (almeno metà delle unità exploration, almeno 8 unità comuni), regola di scelta sulle sole origini exploration con CRPS scalato medio minimo (a parità C2, C3, C1), quantità primarie e secondarie, soglie degli eventi, B1, B2, B3, metriche, bootstrap, Holm, seme, N = 1000, criterio V2.
- Se C1 resta senza supporto in un dominio, non è eleggibile e va riportato.
- Costo: stimato prima del run con le latenze di `run-01/performance.json` e riportato nel report locale. Soglia di arresto: 4 ore.
- Riprendibilità: checkpoint append-only in `.local/phase1c/phase7b-panels/`, con identità di input nell'intestazione. Alla ripresa si verificano identità e assenza di duplicati.
- Riproduzione: `python -m benchmarks.phase7b_panels --output .local/phase1c/phase7b-panels` (con le approvazioni Timestral e l'extra `timestral`), poi `python -m benchmarks.phase7_joint --artifacts .local/phase1c/phase5-r1/forecast_artifacts.jsonl --data-dir .local/phase1c/data --timestral-panels .local/phase1c/phase7b-panels --output .local/phase1c/phase7b-r1`.

Modifica del pre-registro: fissato il 2026-11-21 alle 10:40:12 CET, dopo la validazione della Fase 7 e prima di qualsiasi chiamata del modello per questa fase.

## Riproduzione

Comandi e dipendenze: [README benchmark](README.md#phase-1c--seasonal-multi-series-pipeline).
Run: `benchmarks.pipeline_ablation`; artefatti e dati in `.local/phase1c/`.
