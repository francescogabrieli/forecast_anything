# Forecast Anything — Piano verso il lancio · v4

Versione 4 · 29 novembre 2026 · sostituisce il piano v3 · documento interno

## Cosa cambia

Il v3 metteva al centro una domanda: *conviene usare Timestral dentro Forecast Anything invece che da solo?* Le Fasi 0–7 hanno risposto.

- **Accuratezza:** Timestral 123M da solo è il modello più forte sui nostri dati. La pipeline non lo peggiora (V1 passa 4 su 4), ma neanche lo migliora: sceglie sempre il singolo.
- **Incertezza composta:** le traiettorie congiunte battono quasi sempre gli usi ingenui del modello (serie indipendenti, somma delle mediane). Il criterio V2 però non passa (1 dominio su 4). Restano sperimentali.

Il v4 cambia obiettivo. **Forecast Anything non deve battere il modello: deve renderlo usabile da chiunque, attraverso il proprio assistente.** È lo stesso modello di distribuzione di REA: oggi usare Timestral vuol dire scaricarlo, scrivere codice, gestire dati e calendari. Con Forecast Anything basta chiederlo all'assistente.

Il progetto resta serio: niente dati dal futuro, previsioni immutabili e verificabili, limiti dichiarati, codice a cui gli sviluppatori possono contribuire.

## Obiettivo finale

> Una persona che usa Claude, Codex o un altro assistente MCP installa Forecast Anything con un comando, collega un CSV e ottiene la prima previsione verificabile **in meno di 5 minuti**, senza scrivere codice. Uno sviluppatore esterno apre la sua prima PR senza chiedere aiuto.

## Obiettivi misurabili

| | Obiettivo | Criterio | Stato al 29/11 |
|---|---|---|---|
| A1 | Installazione in un comando | `uvx forecast-anything setup --client …` su macchina pulita; prima previsione < 5 min, download dei pesi escluso | Wheel e setup funzionano (setup in ~5 s con le cache). Manca la pubblicazione su PyPI. |
| A2 | Ogni assistente MCP | Codex, Claude Code e Claude Desktop registrati da `setup`; gli altri client tramite `--client none` | PR #48: tre client più quello generico. Manca la verifica dal vivo su Claude Desktop e Claude Code. |
| A3 | macOS e Linux | Servizio utente su Linux (systemd `--user`) o percorso `up` documentato e testato | Solo macOS (LaunchAgent). |
| A4 | Un assistente lo sa usare | Superficie di tool che un LLM usa senza istruzioni. Tre compiti tipo (collegare un CSV, prevedere, verificare) risolti da Claude e da Codex senza aiuto | 58 tool esposti: probabilmente troppi. Il README ne dichiara 26, CONTRIBUTING 15. |
| A5 | Si può contribuire | CONTRIBUTING coerente, 10 *good first issue*, CI pubblica verde, i connettori come punto d'ingresso documentato | CI e test ci sono. La documentazione è incoerente e manca una lista di issue. |
| A6 | Affermazioni oneste | Ogni numero pubblico viene da un artefatto riproducibile; l'holdout si usa una volta, solo per V1 («mai peggio di Timestral») | Holdout intatto. |
| A7 | Persone vere | 3–5 persone esterne installano e usano il progetto; tempi e blocchi annotati e risolti | Studio sospeso dal 27/10: va riattivato. |

## Fasi

### Fase A · Base pulita · *fatta il 29/11*
- Il lavoro della Fase 7 è nella PR #47, come opzione sperimentale `joint_paths`.
- Checkout principale riallineato a `main`; le vecchie modifiche sono salvate nel branch locale `backup/main-checkout-2026-11-05`.
- Tolti i worktree vuoti e già integrati.

### Fase B · Ogni assistente · *in corso*
- PR #48: `setup --client {codex, claude-code, claude-desktop, none}`.
- Verifica dal vivo con Claude Desktop e Claude Code; matrice di compatibilità aggiornata.
- Valutare Cursor e Windsurf con il percorso generico `none`.

### Fase C · Superficie per l'agente · *PR #49, 29/11*
Prova con un agente Claude reale su un CSV di una panetteria, prima e dopo: da 47 a 11 chiamate, da 4 min 43 s a 60 s, da 0,87 $ a 0,25 $. Profilo essenziale di 13 tool (−81% di definizioni), descrizioni scritte per l'agente, errori con codice e dettagli sanificati.
**Blocco rimasto:** i dati giornalieri in un fuso con l'ora legale (per esempio Europe/Rome) vengono rifiutati, perché la griglia temporale usa durate UTC fisse. È il caso più comune di un utente reale: va risolto prima del lancio.

Piano originale della fase:
- Inventario dei 58 tool: quali usa davvero un assistente nei compiti tipo.
- Un profilo «essenziale» di circa 10–12 tool come default, il resto dietro un'opzione. Descrizioni scritte per un LLM: cosa fa il tool, quando usarlo, cosa restituisce.
- Test con un agente vero: tre compiti tipo, misurando tentativi ed errori di chiamata.

### Fase D · Pacchetto e piattaforme
- Decisioni del proprietario: nome definitivo, account PyPI, organizzazione GitHub.
- Pubblicazione su PyPI con un rilascio firmato dalla CI.
- `uvx forecast-anything setup` come unico comando del quickstart.
- Linux: servizio systemd `--user` con le stesse garanzie del LaunchAgent (stop, restart, remove).
- Licenza dei pesi di Timestral: `setup` la mostra e chiede conferma esplicita prima del download.

### Fase E · Contributori
- Un'unica fonte di verità per le capacità: numero di tool e matrice generati dal codice, non scritti a mano.
- CONTRIBUTING breve: setup, test, come aggiungere un connettore o un operatore.
- 10 *good first issue* reali, tra cui un connettore Parquet, un connettore Google Sheets e il supporto per Cursor.
- Codice di condotta e modello di issue.

### Fase F · Persone esterne
- 3–5 persone con profili diversi: sviluppatore, analista, persona non tecnica che usa Claude.
- Si misurano il tempo fino alla prima previsione, i punti di blocco e le domande fatte.
- Si correggono i blocchi e si ripete con almeno una persona nuova.

### Fase G · Holdout e lancio
- Si esegue l'holdout una volta sola, per V1: la scelta automatica non deve essere peggiore del miglior Timestral singolo. È l'unica affermazione quantitativa sul modello.
- Le traiettorie congiunte si lanciano come funzione sperimentale, senza affermazioni sulla calibrazione.
- Repository pubblico con storia pulita, sito e demo riproducibile.
- Messaggio: *«Timestral, dal tuo assistente. Collega un CSV, chiedi una previsione, verifica più tardi se aveva ragione.»*
- Show HN in un giorno feriale, mattina degli Stati Uniti. Poi r/LocalLLaMA, r/datascience, r/Python e r/ClaudeAI, rispettando le regole di ciascuna community.

## Fuori dal percorso critico
- Fase 8 del v3 (aggregazione temporale, combinazioni con segno): solo se serve a una demo.
- Fase 9 del v3 (tabella «Timestral da solo» contro «Forecast Anything»): diventa un approfondimento da pubblicare dopo il lancio, non una condizione per lanciare.
- C1 (pannelli di Timestral): solo con una cache costruita offline.

## Decisioni che spettano al proprietario
1. Nome, account PyPI e organizzazione GitHub.
2. Riattivazione dello studio con le persone esterne.
3. Quali client supportare ufficialmente al lancio.

## Calendario indicativo
| Settimana | Lavoro |
|---|---|
| 1 (30/11–6/12) | Fase B chiusa, Fase C, decisioni del punto 1 |
| 2 (7–13/12) | Fase D, Fase E |
| 3 (14–20/12) | Fase F, correzioni |
| 4 (21/12–) | Fase G, lancio dopo le feste se il calendario scivola |
