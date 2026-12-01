# Forecast Anything — Piano per migliorare l’accuratezza delle previsioni

Far crescere l’accuratezza di Forecast Anything e costruire una pipeline di previsione che aggiunga valore misurabile a Mistral Timestral. Il lavoro riguarda la qualità delle previsioni puntuali, la calibrazione dell’incertezza e l’affidabilità delle previsioni sulle singole serie.

**L’obiettivo finale è mostrare, su un holdout bloccato e usato una sola volta, che la pipeline batte sia Timestral da solo sia il seasonal-naive con significatività statistica su più domini, con quantili calibrati e risultati riproducibili con un solo comando.**

Il progetto dispone già di:

- Input congelati al momento della previsione e ledger immutabile in SQLite.
- Backtest a più origini. La qualificazione delle watch richiede almeno 30 origini finali non sovrapposte, finestre mai usate e skill positiva misurata.
- Future Graph tipizzato con somme allineate, saldi cumulati, eventi su finestra e controlli su unità e identità dei campioni.
- Interfaccia MCP, worker, watch ricorrenti e spiegazione dei cambiamenti.
- Un benchmark a origini mobili che congela il calendario dei dati, esegue seasonal-naive e Timestral 28M, confronta il MAE sulle stesse origini ed esporta i pannelli di residui dei soli split non finali. [Runner del benchmark](../benchmarks/run.py#L142)

Timestral 28M gira in locale su CPU e produce previsioni puntuali e quantili marginali. Nel benchmark su tre domini ha ottenuto un MAE inferiore al seasonal-naive su attività ed energia e superiore su Online Retail II. Le probabilità congiunte restano sperimentali. Il campionamento da pannelli di residui non ha superato il limite inferiore positivo di Brier skill in alcun dominio. [Benchmark Timestral](../docs/implementation/timestral.md#L30) · [Esperimento sulle traiettorie congiunte](../docs/research/joint-paths.md#L80)

## Fase 0 — Banco di misura

- Scegliere i dataset del benchmark. Usare M5 per il retail, includere un sottoinsieme di M4, GIFT-Eval o fev-bench e coprire uno o due domini non retail, per esempio energia e traffico.
- Riutilizzare il congelamento di calendari e origini. Fissare gli split di sviluppo, validazione e holdout del nuovo benchmark e registrare nel repository gli hash dei file di split. Prendere le decisioni sulla validazione e riservare l’holdout all’unica esecuzione finale.
- Riutilizzare pinball loss e copertura già calcolate dal core. Aggiungere MASE, sMAPE e CRPS o weighted quantile loss. [Metriche esistenti](../src/forecast_anything/evaluation/metrics.py#L21)
- Riutilizzare seasonal-naive e Timestral 28M. Aggiungere ETS, Theta, AutoARIMA e Timestral 123M.
- Estendere il runner a origini mobili con intervalli di confidenza bootstrap e test di Diebold–Mariano. Distinguere nei risultati dati storici, dati sintetici e replay. [Calendario e origini congelate](../benchmarks/run.py#L227)

**Consegna.** Leaderboard e tabella dei modelli di riferimento, riproducibili con un comando.

**Criterio di accettazione.** I risultati dei modelli di riferimento sono stabili tra due esecuzioni. Ogni benchmark registra latenza e memoria su CPU.

## Fase 1 — Ensemble

- Riutilizzare `ForecastProvider` e i contratti esistenti per previsioni puntuali e quantili. [Interfaccia dei provider](../src/forecast_anything/providers/base.py#L16)
- Implementare media e mediana semplici, poi pesi ricavati dagli errori di backtest per serie e orizzonte, infine stacking.
- Partire dai modelli statistici. Aggiungere eventuali foundation model, come Chronos o TimesFM, dopo aver verificato le licenze dei pesi e la compatibilità con l’esecuzione locale.
- Integrare l’ensemble con la selezione del provider già presente nel flusso MCP. [Previsione configurata via MCP](../src/forecast_anything/mcp_adapter/server.py#L264)

**Consegna.** Ensemble configurabile e tabella di ablazione con il confronto fra ensemble e singoli modelli.

**Criterio di accettazione.** L’ensemble batte il miglior modello singolo in validazione con Diebold–Mariano significativo.

## Fase 2 — Correzione dei residui con covariate

- Costruire un modello globale, LightGBM o ridge, che predice l’errore dei modelli base. Riutilizzare i pannelli di residui esportati dal runner dove applicabili. [Esportazione dei residui](../benchmarks/run.py#L382)
- Usare calendario, festività in Italia ed Europa, ritardi dei residui, statistiche rolling e, dove disponibili, prezzi e promozioni.
- Verificare che ogni feature sia disponibile all’origine della previsione. Applicare al correttore la stessa regola già usata per `available_at` nel ramo `known_future` di Timestral. [Controllo nel provider Timestral](../src/forecast_anything/providers/timestral.py#L108)
- Misurare con ablazioni il contributo del calendario e quello delle covariate esterne.

**Consegna.** Modulo di correzione dei residui e risultati delle ablazioni.

**Criterio di accettazione.** Su M5 la pipeline batte il seasonal-naive in validazione con limite inferiore dell’intervallo di confidenza della skill sopra zero.

## Fase 3 — Calibrazione

- Implementare conformal prediction sui residui di backtest, con CQR e conformal adattivo per gestire la deriva.
- Produrre report di copertura nominale ed empirica per dominio e orizzonte. Riportare pinball loss e CRPS o weighted quantile loss.
- Verificare che la ricalibrazione non peggiori il CRPS rispetto a Timestral da solo.

**Consegna.** Quantili calibrati e diagrammi di affidabilità.

**Criterio di accettazione.** La copertura empirica rientra in circa ±3 punti percentuali dai livelli nominali del 50%, 80% e 90% in tutti i domini di validazione.

## Fase 4 — Traiettorie congiunte e riconciliazione

- Sostituire o affiancare il campionamento da pannello di residui con una copula gaussiana sui residui standardizzati. Confrontare i risultati con ECC e Schaake shuffle.
- Applicare la riconciliazione gerarchica MinT alle composizioni del Future Graph e confrontarla con top-down e bottom-up.
- Riutilizzare il test di accettazione basato sul Brier skill. [Test esistente](../experiments/joint_paths.py#L141)

**Consegna.** Campionatore congiunto sperimentale, risultati pubblicati e riconciliazione delle somme allineate.

**Criterio di accettazione.** Il componente è promosso se il limite inferiore di Brier skill è positivo in almeno un dominio. Altrimenti resta sperimentale e si pubblica l’esito.

## Fase 5 — Covariate generate dall’LLM

- Definire uno schema strutturato con evento, intervallo, effetto atteso, fonte e data di disponibilità.
- Consentire all’assistente MCP di proporre covariate. Il validatore scarta quelle indisponibili all’origine della previsione, riutilizzando il controllo temporale del core. [Congelamento delle osservazioni](../src/forecast_anything/temporal.py#L12)
- Usare il backtest per accettare le covariate sulla base del miglioramento misurato.
- Registrare nel ledger la provenienza di ogni covariata generata.

**Consegna.** Flusso MCP per proporre, validare e testare covariate.

**Criterio di accettazione.** La pipeline con covariate LLM migliora rispetto alla stessa pipeline senza di esse in almeno un dominio, senza peggiorare negli altri.

## Fase 6 — Instradamento e fiducia

- Selezionare il metodo per serie in base a stagionalità, intermittenza, lunghezza e volatilità.
- Rilevare i cambi di regime e riponderare l’ensemble dando peso alla storia recente.
- Introdurre un indicatore di affidabilità per ogni previsione e l’astensione esplicita sulle serie dominate dal rumore o che hanno cambiato regime.
- Esporre l’indicatore nei risultati MCP e nella console.

**Consegna.** Indicatore di fiducia e politica di astensione.

**Criterio di accettazione.** L’errore del gruppo ad alta fiducia è inferiore a quello del gruppo a bassa fiducia, con intervalli di confidenza che non si sovrappongono.

## Fase 7 — Valutazione finale

- Eseguire una sola volta il benchmark sull’holdout bloccato.
- Produrre le ablazioni complete con il contributo di ogni componente da solo e in combinazione, gli intervalli bootstrap e i test statistici.
- Pubblicare la leaderboard, il report di riproducibilità, il documento di sintesi e un breve video dimostrativo. Includere i risultati negativi.
- Fornire un comando Docker + uv che rigeneri dati, split, modelli, tabelle e grafici.

**Consegna.** Release con leaderboard, report e istruzioni di riproduzione.

Il report dichiara l’esito di ciascun obiettivo:

| Obiettivo | Criterio finale |
| --- | --- |
| **O1. Battere Timestral da solo** | MASE primaria e sMAPE come controllo. Il limite inferiore dell’intervallo bootstrap al 95% del miglioramento medio è sopra zero in almeno 3 domini su 4. Diebold–Mariano è significativo (`p < 0,05`) nei domini dichiarati vincenti. |
| **O2. Battere il seasonal-naive, retail incluso** | Su M5 la skill è positiva e il limite inferiore del suo intervallo di confidenza è sopra zero. |
| **O3. Calibrare i quantili** | Copertura empirica entro circa ±3 punti percentuali dai livelli nominali del 50%, 80% e 90% in tutti i domini, con CRPS non peggiore di Timestral da solo. |
| **O4. Ottenere probabilità congiunte accettabili** | Almeno un dominio supera il criterio del limite inferiore positivo di Brier skill. Se nessuno lo supera, il componente resta sperimentale e si pubblica comunque il risultato. |
| **O5. Riprodurre il risultato** | Un terzo che parte da zero ottiene gli stessi numeri entro la tolleranza dichiarata usando il comando fornito. |
| **O6. Indicare l’affidabilità della singola previsione** | Ogni previsione riporta un indicatore di affidabilità. L’errore nel gruppo ad alta fiducia è misurabilmente inferiore a quello nel gruppo a bassa fiducia. |
